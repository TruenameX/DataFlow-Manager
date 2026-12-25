#!/bin/sh
# Offline, Linux, pinned JDK 17 and verified Spark distribution only.
set -eu
umask 077
export LC_ALL=C TZ=UTC
unset JAVA_TOOL_OPTIONS JDK_JAVA_OPTIONS _JAVA_OPTIONS CLASSPATH JDK_JAVAC_OPTIONS
: "${JAVA_HOME:?}" "${SPARK_HOME:?}" "${JDK_BUILD:?}" "${SPARK_JARS_SHA256:?}"
test "$("$JAVA_HOME/bin/javac" -version)" = "javac $JDK_BUILD"
case "$JDK_BUILD" in 17.*) ;; *) exit 1 ;; esac
test -f "$SPARK_HOME/jars/spark-sql_2.13-4.3.0.jar"
mkdir dfm-build
(cd "$SPARK_HOME/jars"; sha256sum -- *.jar) > dfm-build/dependencies
printf '%s  dfm-build/dependencies\n' "$SPARK_JARS_SHA256" | sha256sum --check -
for pass in a b; do
  dir="dfm-build/$pass"
  mkdir "$dir"
  "$JAVA_HOME/bin/javac" -encoding UTF-8 -g:none -proc:none --release 17 -cp "$SPARK_HOME/jars/*" -d "$dir" Application.java Transform.java
  (cd "$dir"; printf 'Manifest-Version: 1.0\nMain-Class: dfm.Application\nImplementation-Version: 0.5.7-dev.0\nDFM-Protocol: 1\nSpark-Version: 4.3.0\n\n' > manifest
   "$JAVA_HOME/bin/jar" --create --no-compress --date=2026-01-01T00:00:00Z --file dfm.jar --manifest manifest dfm/*.class)
done
cmp dfm-build/a/dfm.jar dfm-build/b/dfm.jar
sha256sum dfm-build/a/dfm.jar
