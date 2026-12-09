import java.net.URI;
import java.nio.file.FileSystem;
import java.nio.file.FileSystems;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Stream;

/**
 * A large application's start-up, for `@bisbis bench`: loads (without initializing) N classes
 * from the JDK image, so the agent's per-class cost (matching each class it sees) shows.
 */
public final class Load {
    public static void main(String[] a) throws Exception {
        int n = Integer.parseInt(a[0]);
        FileSystem jrt = FileSystems.getFileSystem(URI.create("jrt:/"));
        List<String> names = new ArrayList<>();
        String[] mods = {"java.desktop", "java.xml", "java.sql", "java.management", "java.naming", "jdk.compiler", "java.net.http", "java.base"};
        for (String m : mods) {
            try (Stream<Path> s = Files.walk(jrt.getPath("/modules", m))) {
                s.map(Path::toString).filter(p -> p.endsWith(".class") && !p.endsWith("module-info.class"))
                    .sorted().forEach(p -> names.add(p.substring(("/modules/" + m + "/").length(), p.length() - 6).replace('/', '.')));
            }
        }
        int ok = 0;
        for (String c : names) {
            if (ok >= n) break;
            try { Class.forName(c, false, Load.class.getClassLoader()); ok++; } catch (Throwable t) { }
        }
        System.out.println("loaded " + ok);
    }
}
