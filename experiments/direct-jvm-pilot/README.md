# Direct Java in Bee: Linux pilot

This test loads Commons Lang 3.1 and 3.2 in separate class loaders inside
one JVM in the Bee process. It checks the exact pinned JAR, static method
signature and defining class, then compares eight interleaved calls with
direct Java. The finished Hive carries the JDK, the two JARs and the native
bridge. It needs no Python or separate Java process to run.

Build Bee with the Linux `bee_native_cabi` tag. Use a Java 21 JDK, its
OpenJDK JNI headers, the two Maven Central JARs, and a new output directory.

```sh
PYTHONPATH=. python experiments/direct-jvm-pilot/run.py \
  --bvm /path/to/bvm --jdk /path/to/jdk --include /path/to/jni/include \
  --jars /path/to/jars --out /path/to/new-directory
```

This is a fixed fixture, not a Java binding or runtime sandbox. The script
packages an existing native build with its runtime and tests process exit
with a timeout, including Unicode archive and cache paths. The pilot uses
Linux procfs and a UTF-8 thread locale for the JVM. It does not change
`b bind-jvm` or the supported Hive format.
