import java.security.MessageDigest;

/** JVM start and one SHA-256, for `@bisbis bench` on every Java version (compiled for Java 8). */
public final class Start {
    public static void main(String[] a) throws Exception {
        MessageDigest.getInstance("SHA-256").digest(new byte[64]);
    }
}
