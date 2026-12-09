import java.io.File;
import java.net.URI;
import java.nio.file.FileSystem;
import java.nio.file.FileSystems;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Enumeration;
import java.util.List;
import java.util.jar.JarEntry;
import java.util.jar.JarFile;
import java.util.stream.Stream;

/**
 * A large application's start-up, for `@bisbis bench`: loads (without initializing) N classes
 * from the JDK, so the agent's per-class cost (matching each class it sees) shows. Java 9+
 * reads the class names from the image (jrt:/), Java 8 from rt.jar. Compiled for Java 8.
 */
public final class Load {
    public static void main(String[] a) throws Exception {
        int n = Integer.parseInt(a[0]);
        List<String> names = System.getProperty("java.specification.version").startsWith("1.") ? rtJar() : image();
        int ok = 0;
        for (String c : names) {
            if (ok >= n) break;
            try {
                Class.forName(c, false, Load.class.getClassLoader());
                ok++;
            } catch (Throwable t) {
                // not loadable here: skip
            }
        }
        System.out.println("loaded " + ok);
    }

    static List<String> image() throws Exception {
        FileSystem jrt = FileSystems.getFileSystem(URI.create("jrt:/"));
        List<String> names = new ArrayList<>();
        String[] mods = {"java.desktop", "java.xml", "java.sql", "java.management", "java.naming", "jdk.compiler", "java.net.http", "java.base"};
        for (String m : mods) {
            Path root = jrt.getPath("/modules", m);
            if (!Files.exists(root)) continue;
            String prefix = "/modules/" + m + "/";
            try (Stream<Path> s = Files.walk(root)) {
                s.map(Path::toString).filter(p -> p.endsWith(".class") && !p.endsWith("module-info.class"))
                    .sorted().forEach(p -> names.add(p.substring(prefix.length(), p.length() - 6).replace('/', '.')));
            }
        }
        return names;
    }

    static List<String> rtJar() throws Exception {
        List<String> names = new ArrayList<>();
        for (String p : System.getProperty("sun.boot.class.path").split(File.pathSeparator)) {
            if (!p.endsWith("rt.jar") || !new File(p).isFile()) continue;
            try (JarFile j = new JarFile(p)) {
                for (Enumeration<JarEntry> e = j.entries(); e.hasMoreElements(); ) {
                    String x = e.nextElement().getName();
                    if (x.endsWith(".class")) names.add(x.substring(0, x.length() - 6).replace('/', '.'));
                }
            }
        }
        Collections.sort(names);
        return names;
    }
}
