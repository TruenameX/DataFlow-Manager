package dfm;

import java.io.*;
import java.util.*;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import org.apache.spark.api.java.JavaSparkContext;
import org.apache.spark.scheduler.*;
import org.apache.spark.executor.TaskMetrics;
import org.apache.spark.sql.*;
import org.apache.spark.sql.types.*;

/**
 * Private per-application mount. Inputs are sealed by the gateway before startup.
 * Nothing under /run/dfm-job is a Target. A result requires independent validation.
 */
public final class Application {
    private static final Path ROOT=Path.of("/run/dfm-job");
    private static final int LIMIT=8*1024*1024, ROW=256*1024;
    private static final DataType[] TYPES={DataTypes.IntegerType,DataTypes.LongType,
        DataTypes.BooleanType,DataTypes.StringType};

    private record Shard(int stage, int number, int size, int count, String sha) implements Serializable {}
    private record Receipt(int partition, int number, long attempt, int size, int rows, String sha)
            implements Serializable {}

    private static void require(boolean value) throws IOException {
        if (!value) throw new IOException("invalid_staging");
    }

    private static byte[] read(Path file, int maximum) throws IOException {
        require(Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS));
        try(InputStream in=Files.newInputStream(file,LinkOption.NOFOLLOW_LINKS)){
            byte[] data=in.readNBytes(maximum+1);
            require(data.length<=maximum);
            return data;
        }
    }

    private static String hash(byte[] data) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(data));
    }

    private static Iterator<Row> rows(Shard block, StructType schema, int rowLimit) throws Exception {
        byte[] raw=read(ROOT.resolve("input/"+block.stage()+"-"+block.number()),LIMIT);
        require(raw.length==block.size() && hash(raw).equals(block.sha()));
        ByteBuffer bytes=ByteBuffer.wrap(raw);
        List<Row> rows=new ArrayList<>();
        while(bytes.hasRemaining()){
            int length=bytes.getInt();
            require(length>0 && length<=rowLimit && length<=bytes.remaining() && rows.size()<block.count());
            ByteBuffer row=bytes.slice(bytes.position(),length);
            bytes.position(bytes.position()+length);
            Object[] fields=new Object[schema.size()];
            byte[] bits=new byte[(fields.length+7)/8];
            row.get(bits);
            for (int i=0;i<fields.length;i++){
                if ((bits[i/8]&(1<<(i%8)))!=0){
                    require(schema.apply(i).nullable());
                    continue;
                }
                switch(schema.apply(i).dataType().simpleString()){
                    case "int" -> fields[i]=row.getInt();
                    case "bigint" -> fields[i]=row.getLong();
                    case "boolean" -> { byte b=row.get(); require(b==0 || b==1); fields[i]=b==1; }
                    case "string" -> {
                        int n=row.getInt();
                        require(n>=0 && n<=row.remaining());
                        fields[i]=StandardCharsets.UTF_8.newDecoder().decode(row.slice(row.position(),n)).toString();
                        row.position(row.position()+n);
                    }
                    default -> throw new IOException();
                }
            }
            require(!row.hasRemaining());
            rows.add(RowFactory.create(fields));
        }
        require(rows.size()==block.count());
        var task=org.apache.spark.TaskContext.get();
        String executor=org.apache.spark.SparkEnv.get().executorId();
        require(executor.matches("[0-9]{1,15}"));
        String proof=task.stageId()+" "+task.stageAttemptNumber()+" "+task.taskAttemptId()+" "+executor+" "
            +block.stage()+" "+block.number()+" "+rows.size()+" "+raw.length+" "+block.sha()+"\n";
        Files.writeString(ROOT.resolve("attempts/read-"+task.taskAttemptId()+"-"+block.stage()+"-"+block.number()),
            proof,StandardCharsets.US_ASCII,StandardOpenOption.CREATE_NEW);
        return rows.iterator();
    }

    private static byte[] encode(Row row, ByteBuffer buf) throws IOException {
        buf.clear();
        Arrays.fill(buf.array(),0,(row.size()+7)/8,(byte)0);
        buf.position((row.size()+7)/8);
        for(int i=0;i<row.size();i++){
            Object v=row.get(i);
            if(v==null) buf.put(i/8,(byte)(buf.get(i/8)|(1<<(i%8))));
            else if(v instanceof Integer n) buf.putInt(n);
            else if(v instanceof Long n) buf.putLong(n);
            else if(v instanceof Boolean b) buf.put((byte)(b?1:0));
            else if(v instanceof String s) {
                byte[] raw=s.getBytes(StandardCharsets.UTF_8);
                buf.putInt(raw.length).put(raw);
            } else throw new IOException();
        }
        return Arrays.copyOf(buf.array(),buf.position());
    }

    private static Receipt save(int part,int index,int count,ByteBuffer buf) throws Exception {
        long attempt=org.apache.spark.TaskContext.get().taskAttemptId();
        byte[] data=Arrays.copyOf(buf.array(),buf.position());
        Path file=ROOT.resolve("attempts/"+part+"-"+index+"-"+attempt);
        Files.write(file,data,StandardOpenOption.CREATE_NEW,StandardOpenOption.SYNC);
        return new Receipt(part,index,attempt,data.length,count,hash(data));
    }

    private static Iterator<Receipt> write(Integer part, Iterator<Row> it, int quota,
            int batchSize, int batchRows, int rowSize, int maxBlocks) throws Exception {
        ByteBuffer buf=ByteBuffer.allocate(Math.min(batchSize,quota));
        ByteBuffer rowBuffer=ByteBuffer.allocate(rowSize);
        List<Receipt> results=new ArrayList<>();
        int count=0;
        while(it.hasNext()){
            byte[] row=encode(it.next(),rowBuffer);
            require(row.length+4<=quota && row.length+4<=batchSize);
            quota-=row.length+4;
            if(buf.remaining()<row.length+4 || count==batchRows){
                require(results.size()+1<maxBlocks);
                results.add(save(part,results.size(),count,buf));
                buf.clear();
                count=0;
            }
            buf.putInt(row.length).put(row);
            count++;
        }
        if(count>0) results.add(save(part,results.size(),count,buf));
        results.add(new Receipt(part,-1,org.apache.spark.TaskContext.get().taskAttemptId(),
            results.size(),results.stream().mapToInt(Receipt::rows).sum(),""));
        return results.iterator();
    }

    // Private application mount. No SQL, row values, error strings or Spark properties.
    static final class Observer extends SparkListener {
        private final long start=System.nanoTime();
        private int remaining=8192;

        synchronized void event(String line) {
            if (--remaining<0) return;
            try {
                Files.writeString(ROOT.resolve("events"),line+" "+((System.nanoTime()-start)/1000000)+"\n",
                    StandardCharsets.US_ASCII,StandardOpenOption.CREATE,StandardOpenOption.APPEND,LinkOption.NOFOLLOW_LINKS);
            } catch(IOException e) { throw new UncheckedIOException(e); }
        }
        @Override public void onJobStart(SparkListenerJobStart e) {
            event("JOB "+e.jobId());
        }
        @Override public void onTaskEnd(SparkListenerTaskEnd e) {
            TaskInfo info=e.taskInfo();
            TaskMetrics m=e.taskMetrics();
            if (!info.successful() || m==null || !info.executorId().matches("[0-9]{1,15}")) return;
            event("TASK "+e.stageId()+" "+e.stageAttemptId()+" "+info.taskId()+" "+info.executorId()
                +" "+m.shuffleReadMetrics().totalBytesRead()+" "+m.shuffleWriteMetrics().bytesWritten()
                +" "+m.diskBytesSpilled()+" "+m.memoryBytesSpilled());
        }
    }

    public static void main(String[] args) throws Exception {
        require(args.length==0);
        // No endpoint, path, bytecode, SQL or options can be supplied in the plan.
        byte[] plan=read(ROOT.resolve("instructions"),65536);
        try(SparkSession session=SparkSession.builder().appName("dfm-spark-v1").getOrCreate()){
            var ctx=session.sparkContext();
            require(ctx.master().startsWith("spark://") && session.version().equals("4.3.0"));
            require(ctx.applicationId().matches("app-[0-9-]{1,80}"));
            Observer observer=new Observer();
            ctx.addSparkListener(observer);
            observer.event("APP "+ctx.applicationId());
            var sc=JavaSparkContext.fromSparkContext(ctx);
            var sources=new HashMap<Integer,Dataset<Row>>();
            var in=new DataInputStream(new ByteArrayInputStream(read(ROOT.resolve("index"),524288)));
            int stageBytes=in.readInt(),batchSize=in.readInt(),batchRows=in.readInt(),rowSize=in.readInt();
            require(stageBytes>0 && stageBytes<=512*1024*1024 && batchSize>0 && batchSize<=LIMIT &&
                    batchRows>0 && batchRows<=10000 && rowSize>0 && rowSize<=ROW);
            int remaining=stageBytes;
            int n=in.readInt();
            require(n==1 || n==2);
            for(int j=0;j<n;j++){
                int stage=in.readInt(),width=in.readInt();
                require(stage>=0 && stage<63 && !sources.containsKey(stage) && width>0 && width<=128);
                var fields=new ArrayList<StructField>();
                for(int i=0;i<width;i++)
                    fields.add(DataTypes.createStructField("c"+i,TYPES[in.readUnsignedByte()],in.readBoolean()));
                StructType schema=DataTypes.createStructType(fields);
                int total=in.readInt();
                require(total>=0 && total<=4096);
                var blocks=new ArrayList<Shard>();
                for(int i=0;i<total;i++){
                    int bytes=in.readInt(),count=in.readInt();
                    require(bytes>0 && bytes<=batchSize && count>0 && count<=batchRows && bytes<=remaining);
                    remaining-=bytes;
                    blocks.add(new Shard(stage,i,bytes,count,HexFormat.of().formatHex(in.readNBytes(32))));
                }
                var rdd=sc.parallelize(blocks,Math.max(1,total)).flatMap(b -> rows(b,schema,rowSize));
                sources.put(stage,session.createDataFrame(rdd,schema));
            }
            require(in.available()==0);
            var result=Transform.apply(plan,sources).javaRDD();
            int partitions=result.getNumPartitions();
            require(partitions>0 && partitions<=4096 && stageBytes>=partitions);
            var receipts=result.mapPartitionsWithIndex((part,it) ->
                write(part,it,stageBytes/partitions,batchSize,batchRows,rowSize,4096/partitions),false);
            Path output=ROOT.resolve("receipts.pending");
            try(var out=new DataOutputStream(Files.newOutputStream(output,StandardOpenOption.CREATE_NEW,StandardOpenOption.SYNC))){
                var it=receipts.collect().iterator();
                out.writeInt(partitions);
                int count=0,finished=0;
                while(it.hasNext()){
                    require(++count<=4096+partitions);
                    Receipt r=it.next();
                    require(r.partition()==finished);
                    if(r.number()==-1) finished++;
                    out.writeInt(r.partition());out.writeInt(r.number());out.writeLong(r.attempt());
                    out.writeInt(r.size());out.writeInt(r.rows());out.write(HexFormat.of().parseHex(r.sha()));
                }
                require(finished==partitions);
            }
            Files.move(output,ROOT.resolve("receipts"),StandardCopyOption.ATOMIC_MOVE);
        }
    }
}
