import java.lang.management.ManagementFactory;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.security.*;
import java.security.spec.ECGenParameterSpec;
import java.security.spec.MGF1ParameterSpec;
import java.security.spec.PSSParameterSpec;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * bisbis workloads for lexcipher-java. Java 8 source level, no dependencies.
 *
 *   java [-javaagent:...] Bench bench  <seconds>      one line per operation: "RESULT <label>\t<ops/s>"
 *   java [-javaagent:...] Bench stress <seconds> <threads>   every operation on N threads at once
 *   java [-javaagent:...] Bench leak   <seconds>      RSS / heap after GC in three phases
 *   java [-javaagent:...] Bench flame  <seconds>      the bench mix in a loop, for a profiler
 *   java [-javaagent:...] Bench work   <n>            every operation n times (resource use)
 *   java [-javaagent:...] Bench noop                  JVM start and one digest
 *
 * Without the agent this is the "default" baseline. An operation the policy refuses prints
 * "RESULT <label>\trefused".
 */
public class Bench {
    interface Op { void run() throws Exception; }

    static final byte[] B64 = new byte[64], B1K = new byte[1024], B16K = new byte[16384];
    static final SecureRandom RND = new SecureRandom();

    interface Setup { Op make() throws Exception; }

    /** label -> setup. Each setup builds its own objects, so one refusal hides nothing else. */
    static Map<String, Setup> setups() {
        Map<String, Setup> m = new LinkedHashMap<>();
        m.put("MessageDigest SHA-256 64 B", () -> { MessageDigest d = MessageDigest.getInstance("SHA-256"); return () -> d.digest(B64); });
        m.put("MessageDigest SHA-256 16 KiB", () -> { MessageDigest d = MessageDigest.getInstance("SHA-256"); return () -> d.digest(B16K); });
        m.put("MessageDigest.getInstance SHA-256", () -> () -> MessageDigest.getInstance("SHA-256"));
        m.put("Mac HmacSHA256 1 KiB", () -> {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(new byte[32], "HmacSHA256"));
            return () -> mac.doFinal(B1K);
        });
        m.put("Mac.init HmacSHA256", () -> {
            Mac mac = Mac.getInstance("HmacSHA256");
            SecretKeySpec k = new SecretKeySpec(new byte[32], "HmacSHA256");
            return () -> mac.init(k);
        });
        for (final int size : new int[] {64, 16384}) {
            m.put("Cipher AES-256-GCM init + " + (size == 64 ? "64 B" : "16 KiB"), () -> {
                Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
                SecretKeySpec k = new SecretKeySpec(new byte[32], "AES");
                byte[] iv = new byte[12], in = new byte[size];
                return () -> {
                    RND.nextBytes(iv);
                    c.init(Cipher.ENCRYPT_MODE, k, new GCMParameterSpec(128, iv));
                    c.doFinal(in);
                };
            });
        }
        m.put("Cipher.getInstance AES/GCM/NoPadding", () -> () -> Cipher.getInstance("AES/GCM/NoPadding"));
        m.put("Signature ECDSA P-384 sign", () -> {
            KeyPair kp = ec("secp384r1");
            Signature s = Signature.getInstance("SHA384withECDSA");
            return () -> { s.initSign(kp.getPrivate()); s.update(B1K); s.sign(); };
        });
        m.put("Signature ECDSA P-384 verify", () -> {
            KeyPair kp = ec("secp384r1");
            Signature s = Signature.getInstance("SHA384withECDSA");
            s.initSign(kp.getPrivate());
            s.update(B1K);
            byte[] sig = s.sign();
            return () -> { s.initVerify(kp.getPublic()); s.update(B1K); s.verify(sig); };
        });
        m.put("KeyAgreement ECDH P-384", () -> {
            KeyPair a = ec("secp384r1"), b = ec("secp384r1");
            KeyAgreement ka = KeyAgreement.getInstance("ECDH");
            return () -> { ka.init(a.getPrivate()); ka.doPhase(b.getPublic(), true); ka.generateSecret(); };
        });
        m.put("KeyPairGenerator EC P-256", () -> () -> ec("secp256r1"));
        // Finite-field DH: the policy's dh.keygen / dh.keyexch rules decide these (format v4).
        m.put("KeyAgreement DH ffdhe3072 init + secret", () -> {
            KeyPairGenerator g = KeyPairGenerator.getInstance("DH");
            g.initialize(3072);
            KeyPair a = g.generateKeyPair();
            KeyPairGenerator g2 = KeyPairGenerator.getInstance("DH");
            g2.initialize(((javax.crypto.interfaces.DHKey) a.getPublic()).getParams());
            KeyPair b = g2.generateKeyPair();
            KeyAgreement ka = KeyAgreement.getInstance("DH");
            return () -> { ka.init(a.getPrivate()); ka.doPhase(b.getPublic(), true); ka.generateSecret(); };
        });
        m.put("KeyPairGenerator DH 3072 (given group)", () -> {
            KeyPairGenerator g = KeyPairGenerator.getInstance("DH");
            g.initialize(3072);
            javax.crypto.spec.DHParameterSpec ps = ((javax.crypto.interfaces.DHKey) g.generateKeyPair().getPublic()).getParams();
            return () -> {
                KeyPairGenerator k = KeyPairGenerator.getInstance("DH");
                k.initialize(ps);
                k.generateKeyPair();
            };
        });
        m.put("Signature RSA-3072 PSS sign", () -> {
            KeyPairGenerator g = KeyPairGenerator.getInstance("RSA");
            g.initialize(3072);
            KeyPair kp = g.generateKeyPair();
            Signature s = Signature.getInstance("RSASSA-PSS");
            s.setParameter(new PSSParameterSpec("SHA-256", "MGF1", MGF1ParameterSpec.SHA256, 32, 1));
            return () -> { s.initSign(kp.getPrivate()); s.update(B1K); s.sign(); };
        });
        m.put("SecureRandom nextBytes 32 B", () -> { byte[] b = new byte[32]; return () -> RND.nextBytes(b); });
        m.put("SecureRandom.getInstance DRBG", () -> () -> SecureRandom.getInstance("DRBG"));
        return m;
    }

    static KeyPair ec(String curve) throws Exception {
        KeyPairGenerator g = KeyPairGenerator.getInstance("EC");
        g.initialize(new ECGenParameterSpec(curve));
        return g.generateKeyPair();
    }

    /** The operations whose setup works (and runs once) under the current policy. */
    static Map<String, Op> ops() {
        Map<String, Op> m = new LinkedHashMap<>();
        for (Map.Entry<String, Setup> e : setups().entrySet()) {
            try {
                Op op = e.getValue().make();
                op.run();
                m.put(e.getKey(), op);
            } catch (Throwable t) {
                m.put(e.getKey(), null);
            }
        }
        return m;
    }

    static Map<String, Op> working() {
        Map<String, Op> m = new LinkedHashMap<>(ops());
        m.values().removeIf(Objects::isNull);
        return m;
    }

    static double measure(Op op, long nanos) throws Exception {
        long n = 0, t0 = System.nanoTime(), end = t0 + nanos;
        while (true) {
            for (int i = 0; i < 16; i++) op.run();
            n += 16;
            long t = System.nanoTime();
            if (t >= end) return n * 1e9 / (t - t0);
        }
    }

    static void bench(int seconds) throws Exception {
        Map<String, Op> m = ops();
        for (Map.Entry<String, Op> e : m.entrySet()) {
            if (e.getValue() == null) {
                System.out.println("RESULT " + e.getKey() + "\trefused");
                continue;
            }
            try {
                measure(e.getValue(), 300_000_000L);                // JIT warm-up
                double ops = measure(e.getValue(), seconds * 1_000_000_000L);
                System.out.printf(Locale.ROOT, "RESULT %s\t%.2f%n", e.getKey(), ops);
            } catch (Throwable t) {
                System.out.println("RESULT " + e.getKey() + "\trefused");
            }
        }
    }

    static int stress(int seconds, int threads) throws Exception {
        Map<String, Op> m = working();
        if (m.isEmpty()) {
            System.out.println("FAIL  stress: no working operations under current policy");
            return 1;
        }
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        long end = System.nanoTime() + seconds * 1_000_000_000L;
        AtomicLong done = new AtomicLong(), errors = new AtomicLong();
        AtomicReference<Throwable> firstError = new AtomicReference<>();
        AtomicReference<String> firstErrorOp = new AtomicReference<>();
        List<Future<?>> fs = new ArrayList<>();
        for (int t = 0; t < threads; t++) {
            final int id = t;
            fs.add(pool.submit(() -> {
                // working() already verified every included operation is allowed by the active
                // policy; any Throwable here is an unexpected concurrency, agent, or JNI failure.
                List<Map.Entry<String, Op>> list = new ArrayList<>(working().entrySet());
                if (list.isEmpty()) {
                    errors.incrementAndGet();
                    firstError.compareAndSet(null, new IllegalStateException("worker found no working operations"));
                    firstErrorOp.compareAndSet(null, "setup");
                    return null;
                }
                int idx = id % list.size();
                while (System.nanoTime() < end) {
                    Map.Entry<String, Op> entry = list.get(idx);
                    idx = (idx + 1) % list.size();
                    try {
                        entry.getValue().run();
                        done.incrementAndGet();
                    } catch (Throwable x) {
                        errors.incrementAndGet();
                        if (firstError.compareAndSet(null, x)) {
                            firstErrorOp.set(entry.getKey());
                        }
                    }
                }
                return null;
            }));
        }
        for (Future<?> f : fs) f.get(seconds + 120L, TimeUnit.SECONDS);
        pool.shutdown();
        if (errors.get() > 0 || done.get() == 0) {
            Throwable err = firstError.get();
            System.out.println("FAIL  stress: " + errors.get() + " errors (" + threads + " threads, "
                    + done.get() + " operations, " + m.size() + " kinds"
                    + (err != null ? ", first in " + firstErrorOp.get() + ": " + err : "") + ")");
            if (err != null) err.printStackTrace(System.out);
            return 1;
        }
        System.out.println("PASS  " + threads + " threads, " + done.get() + " operations, "
                + "0 errors, " + m.size() + " kinds");
        return 0;
    }

    static long rssKb() {
        try {
            for (String l : Files.readAllLines(Paths.get("/proc/self/status")))
                if (l.startsWith("VmRSS:")) return Long.parseLong(l.replaceAll("[^0-9]", ""));
        } catch (Exception ignored) { }
        return -1;
    }

    static long heapAfterGc() {
        for (int i = 0; i < 3; i++) System.gc();
        Runtime r = Runtime.getRuntime();
        return (r.totalMemory() - r.freeMemory()) / 1024;
    }

    /** Three equal phases. A leak shows as growth between phase 2 and 3 (phase 1 is warm-up). */
    static int leak(int seconds) throws Exception {
        Map<String, Op> m = working();
        long[] rss = new long[3], heap = new long[3];
        long n = 0;
        for (int p = 0; p < 3; p++) {
            long end = System.nanoTime() + seconds * 1_000_000_000L / 3;
            while (System.nanoTime() < end)
                for (Op op : m.values()) {
                    try { op.run(); n++; } catch (Throwable ignored) { }
                }
            heap[p] = heapAfterGc();
            rss[p] = rssKb();
            long committed = Runtime.getRuntime().totalMemory() / 1024;
            System.out.println("phase " + (p + 1) + ": RSS " + rss[p] + " kB, committed heap "
                    + committed + " kB, heap after GC " + heap[p] + " kB, " + n + " operations");
        }
        long limitMb = Long.getLong("leak.mb", 8);
        long dr = (rss[2] - rss[1]) / 1024, dh = (heap[2] - heap[1]) / 1024;
        boolean rssOk = dr <= limitMb;
        boolean heapOk = dh <= limitMb;
        System.out.println((rssOk ? "PASS" : "FAIL") + "  native + heap RSS growth phase 2 -> 3: " + dr + " MB (limit " + limitMb + " MB)");
        System.out.println((heapOk ? "PASS" : "FAIL") + "  heap growth after GC phase 2 -> 3: " + dh + " MB (limit " + limitMb + " MB)");
        System.out.println("NOTE pid " + ManagementFactory.getRuntimeMXBean().getName());
        return (rssOk && heapOk) ? 0 : 1;
    }

    static void flame(int seconds) throws Exception {
        Map<String, Op> m = working();
        long end = System.nanoTime() + seconds * 1_000_000_000L;
        long n = 0;
        while (System.nanoTime() < end)
            for (Op op : m.values()) {
                try { for (int i = 0; i < 50; i++) op.run(); n += 50; } catch (Throwable ignored) { }
            }
        System.out.println("PASS  " + n + " operations");
    }

    /** A fixed amount of work: every working operation n times (for CPU / memory comparison). */
    static void work(int n) throws Exception {
        for (Op op : working().values())
            for (int i = 0; i < n; i++) op.run();
    }

    public static void main(String[] a) throws Exception {
        String mode = a.length > 0 ? a[0] : "bench";
        int seconds = a.length > 1 ? Integer.parseInt(a[1]) : 1;
        int exitCode = 0;
        switch (mode) {
            case "bench": bench(seconds); break;
            case "stress": exitCode = stress(seconds, a.length > 2 ? Integer.parseInt(a[2]) : Runtime.getRuntime().availableProcessors()); break;
            case "leak": exitCode = leak(seconds); break;
            case "flame": flame(seconds); break;
            case "noop": MessageDigest.getInstance("SHA-256").digest(B64); break;
            case "work": work(seconds); break;
            default: System.err.println("modes: bench | stress | leak | flame | work | noop"); System.exit(2);
        }
        System.exit(exitCode);
    }
}
