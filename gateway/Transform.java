package dfm;

import java.io.*;
import java.util.*;
import org.apache.spark.sql.*;
import static org.apache.spark.sql.functions.*;

/** Compile gateway-generated positional instructions. Never parse client SQL. */
public final class Transform {
    private static String key(int i) { return "c"+i; }

    private static int[] indices(DataInputStream in) throws IOException {
        int n=in.readInt();
        if (n<0 || n>128) throw new IOException();
        int[] a=new int[n];
        for (int i=0;i<n;i++) a[i]=in.readInt();
        return a;
    }

    private static Column predicate(DataInputStream in, Dataset<Row> a, int depth) throws IOException {
        if (depth>16) throw new IOException();
        int op=in.readInt();
        if (op==0) return predicate(in,a,depth+1).and(predicate(in,a,depth+1));
        Column c=a.col(key(in.readInt()));
        return switch(op) {
            case 1 -> c.isNull();
            case 2 -> c.isNotNull();
            case 3 -> c.equalTo(in.readLong());
            case 4 -> c.notEqual(in.readLong());
            case 5 -> c.lt(in.readLong());
            case 6 -> c.leq(in.readLong());
            case 7 -> c.gt(in.readLong());
            case 8 -> c.geq(in.readLong());
            default -> throw new IOException();
        };
    }

    public static Dataset<Row> apply(byte[] plan, Map<Integer,Dataset<Row>> sources) throws IOException {
        if (plan.length>65536) throw new IOException();
        DataInputStream in=new DataInputStream(new ByteArrayInputStream(plan));
        int size=in.readInt();
        if (size<2 || size>63) throw new IOException();
        List<Dataset<Row>> stages=new ArrayList<>();
        String[] types={"int","bigint","boolean","string"};
        for (int stage=0;stage<size;stage++) {
            int op=in.readInt();
            Dataset<Row> left=op==0?null:stages.get(in.readInt());
            Dataset<Row> right=op==5?stages.get(in.readInt()):null;
            int width=in.readInt();
            if (width<1 || width>128) throw new IOException();
            String[] schema=new String[width];
            for(int i=0;i<width;i++) {
                schema[i]=types[in.readInt()];
                in.readInt(); // Physical nullability is checked on the actual rows by DFM.
            }
            Dataset<Row> next;
            switch(op) {
                case 0 -> next=Objects.requireNonNull(sources.get(stage));
                case 1,2 -> {
                    int[] ids=indices(in);
                    Column[] columns=new Column[ids.length];
                    for(int i=0;i<ids.length;i++) columns[i]=left.col(key(ids[i])).alias(key(i));
                    next=left.select(columns);
                }
                case 3 -> next=left.filter(predicate(in,left,0));
                case 4 -> {
                    next=left;
                    for(int i:indices(in)) next=next.withColumn(key(i),next.col(key(i)).cast("bigint"));
                }
                case 5 -> {
                    Dataset<Row> l=left.alias("l"),r=right.alias("r");
                    Column on=col("l."+key(in.readInt())).equalTo(col("r."+key(in.readInt())));
                    int n=l.columns().length;
                    Column[] columns=new Column[width];
                    for(int i=0;i<width;i++) columns[i]=col(i<n?"l."+key(i):"r."+key(i-n)).alias(key(i));
                    next=l.join(r,on,"inner").select(columns);
                }
                case 6 -> {
                    int[] group=indices(in),agg=indices(in);
                    Column[] keys=new Column[group.length],counts=new Column[agg.length];
                    for(int i=0;i<keys.length;i++) keys[i]=left.col(key(group[i]));
                    for(int i=0;i<counts.length;i++)
                        counts[i]=count(agg[i]==-1?lit(1):left.col(key(agg[i]))).alias("n"+i);
                    String[] names=new String[width];
                    for(int i=0;i<width;i++) names[i]=key(i);
                    next=left.groupBy(keys).agg(counts[0],Arrays.copyOfRange(counts,1,counts.length)).toDF(names);
                }
                default -> throw new IOException();
            }
            if(next.columns().length!=width) throw new IOException();
            for(int i=0;i<width;i++)
                if(!next.columns()[i].equals(key(i)) ||
                   !next.schema().apply(i).dataType().simpleString().equals(schema[i])) throw new IOException();
            stages.add(next);
        }
        if(in.available()!=0) throw new IOException();
        return stages.get(size-1);
    }
}
