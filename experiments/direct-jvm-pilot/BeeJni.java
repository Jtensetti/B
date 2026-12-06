import java.nio.file.Path;
import java.nio.file.Files;
import java.net.URL;
import java.net.URLClassLoader;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;

public final class BeeJni {
    private static final URLClassLoader[] loaders = new URLClassLoader[2];
    private static final Method[] methods = new Method[2];

    public static void open(String oldName, String newName) throws Exception {
        String[] jars = {oldName, newName};
        for (int i=0; i<jars.length; i++) {
            // Preserve the loader's ASCII path. Compare filesystem identity
            // separately instead of replacing that path with an encoded name.
            Path jar = Path.of(jars[i]).toAbsolutePath().normalize();
            loaders[i] = new URLClassLoader(new URL[] {jar.toUri().toURL()}, ClassLoader.getPlatformClassLoader());
            Class<?> type = Class.forName("org.apache.commons.lang3.BooleanUtils", false, loaders[i]);
            Method method = type.getDeclaredMethod("xor", boolean[].class);
            var source = method.getDeclaringClass().getProtectionDomain().getCodeSource();
            if (source == null || !Files.isSameFile(Path.of(source.getLocation().toURI()), jar) ||
                method.getReturnType() != boolean.class || !Modifier.isStatic(method.getModifiers()) ||
                !Modifier.isPublic(method.getModifiers())) throw new IllegalStateException("Pinned xor(boolean[]) -> boolean unavailable");
            methods[i] = method;
        }
        if (methods[0].getDeclaringClass() == methods[1].getDeclaringClass()) throw new IllegalStateException("Unisolated providers");
    }

    public static int probe(int selected, int mask) throws Exception {
        return (boolean) methods[selected].invoke(null, (Object) new boolean[] {
          (mask & 4) != 0, (mask & 2) != 0, (mask & 1) != 0}) ? 1 : 0;
    }

    public static void close() throws Exception {
        for (var loader : loaders) if (loader != null) loader.close();
    }

    public static void main(String[] args) throws Exception {
        open(args[0], args[1]);
        for (int i=2; i < args.length; i+=2) System.out.println(probe(Integer.parseInt(args[i]),Integer.parseInt(args[i+1])));
        close();
    }
}
