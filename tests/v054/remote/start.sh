set -eu
export HADOOP_HEAPSIZE_MAX=320
mkdir -p /tmp/conf
cp -r /opt/hadoop/etc/hadoop/* /tmp/conf
export HADOOP_CONF_DIR=/tmp/conf
cat >/tmp/conf/core-site.xml <<'XML'
<configuration>
<property><name>fs.defaultFS</name><value>hdfs://127.0.0.1:9000</value></property>
</configuration>
XML
cat >/tmp/conf/hdfs-site.xml <<'XML'
<configuration>
<property><name>dfs.replication</name><value>1</value></property>
<property><name>dfs.namenode.http-address</name><value>127.0.0.1:9870</value></property>
<property><name>dfs.datanode.http.address</name><value>127.0.0.1:9864</value></property>
<property><name>dfs.datanode.address</name><value>127.0.0.1:9866</value></property>
<property><name>dfs.datanode.ipc.address</name><value>127.0.0.1:9867</value></property>
<property><name>dfs.datanode.hostname</name><value>localhost</value></property>
<property><name>dfs.namenode.safemode.extension</name><value>100</value></property>
<property><name>dfs.namenode.fs-limits.max-directory-items</name><value>512</value></property>
</configuration>
XML
if [ ! -d /tmp/hadoop-hadoop/dfs/name/current ]; then
  hdfs namenode -format -nonInteractive > /tmp/setup 2>&1
fi
hdfs namenode > /tmp/nn 2>&1 &
hdfs datanode > /tmp/dn 2>&1 &
for i in {1..40}; do
  if hdfs dfs -mkdir -p /data > /tmp/ready 2>&1; then break; fi
  sleep 1
done
hdfs dfs -chown files /data
hdfs dfs -chmod 700 /data
wait
