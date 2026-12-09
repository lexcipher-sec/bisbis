<p align="center">
  <img src="assets/bisbis.png" width="220" alt="bisbis, the lexcipher-sec test cat">
</p>

<h1 align="center">bisbis</h1>

<p align="center">
  The test cat of <a href="https://github.com/lexcipher-sec">lexcipher-sec</a>.<br>
  Mention it on a pull request; it runs the tests, benchmarks, leak and loop checks, and answers on the PR, pass or fail.
</p>

---

*Bisbis* (بسبس) is what you call a cat in Egypt. Cats hunt mice; this one hunts bugs,
leaks, loops and slowdowns. It wears the owl's colours: hand-inked, keyhole pupils, and one
red thing, the stopwatch on its collar.

## Commands

Comment on a pull request in a repository that uses bisbis (organization members only):

| Comment | What runs |
|---|---|
| `@bisbis tests` | the repository's test suites, each under a watchdog |
| `@bisbis cpu` | parallel stress of the hot paths: livelocks, deadlocks, CPU spinning |
| `@bisbis leaks` | valgrind memcheck, and memory growth in a long-running process |
| `@bisbis bench` | benchmarks: **default** (no lexcipher) vs **main** vs **this PR**, with charts |
| `@bisbis flame` | CPU flamegraphs of the PR under load |
| `@bisbis all` | all of the above |
| `@bisbis help` | this list |

Several at once: `@bisbis bench flame`. Benchmark rounds: `@bisbis bench rounds=5` (1 to 9, default 3).

bisbis reacts 👀, posts *"On it"*, and edits that comment with the results when every suite
has finished, failed or been stopped. 🚀 on your comment means all green; 😕 means something
needs a look.

## What the report shows

**Every script runs under a watchdog** ([`bot/watch.py`](bot/watch.py)). It samples CPU and
memory of the whole process tree every second and stops a script that:

| Status | Meaning |
|---|---|
| 🔁 loop | no output for a while **and** at least 80 % of a core busy: spinning |
| ⏸️ hang | no output for a while and idle: waiting on a lock, a socket, a child |
| ⏱️ timeout | still running at the hard limit |

Before stopping it, bisbis takes the stacks of the busiest processes (`eu-stack`, else `gdb`),
so the report shows *where* it was stuck, not only that it was. Every row also shows wall
time, CPU time, CPU ÷ wall and peak RSS.

**Benchmarks** run every configuration in interleaved rounds, rotating the order each round,
and report the median, so drift on a shared CI machine hits all sides alike:

- `default`: the platform with no lexcipher at all (OpenSSL's default provider; Java with no agent),
- `main`: lexcipher built from the base branch,
- `pr`: lexcipher built from the pull request.

The table has *PR vs main* (did this PR change anything?) and *PR vs default* (what does
lexcipher cost?), and two Mermaid charts. 🐢 marks an operation slower than main by more than
10 % **and** more than the spread between rounds; key generation is never judged, its time
is random.

**Resource use** is a second table, lower is better: wall time, CPU time and peak RSS of the
same work under `default`, `main` and `pr`. For OpenSSL: a process that starts with the
provider (load, policy verification, one hash), an EC key generation, and an `s_server`
answering 300 TLS 1.3 handshakes. For Java: JVM start with and without the agent (a small
program, and one that loads 6000 classes as a large application does), and every JCA
operation 2000 times. 🐢 here means the PR *uses more* than main.

**JVM start-up by Java version** (Java): the same start-up, a small program and one that
loads 6000 classes, on Java 8, 11, 17, 21 and 25 (installed by `actions/setup-java`;
`JAVA_VERSIONS` changes the list). One table gives time and memory. A second counts where
start-up goes: classes loaded, methods JIT-compiled, and the install time the agent reports.
Counts barely move between runs, so they show a change that wall time hides in its noise.
The cost differs between versions (Java 8 has no modules; Java 24+ restricts JNI), so a
change that is slower on one version only shows there.

**Flamegraphs** are published to this repository's GitHub Pages and shown as a thumbnail
that opens the interactive SVG, with the hottest functions and the share of CPU time spent
in lexcipher frames.

## Suites per repository

Each repository has a folder named after it, with one script per suite:

```
lexcipher-openssl/   runs in AlmaLinux 10 (OpenSSL 3.5), see `container`
  tests.sh   cargo test + every tests/integration script and example profile
  cpu.sh     openssl speed -multi N, N parallel TLS 1.3 clients, 200 parallel provider inits
  leaks.sh   tests/integration/memcheck.sh + s_server RSS growth over 2000 handshakes
  bench.sh   openssl speed (digests, AEAD, ECDSA, ECDH, X25519, Ed25519, RSA, ML-KEM, ML-DSA)
             + TLS 1.3 handshakes/s + HMAC in 1 and all-core threads of one process
             (lock contention, bot/mt.c), and resource use (CPU, wall, peak RSS)
  flame.sh   perf: small-buffer digests/HMAC/AES-GCM, and TLS 1.3 handshakes
lexcipher-java/      runs on the runner (Rust, Temurin 21, Docker)
  tests.sh   cargo test + tests/java/run.sh on Temurin 8, 17, 21, 25
  cpu.sh     every JCA operation on N and 4N threads through the agent
  leaks.sh   JVM RSS and heap growth over three phases + valgrind on the native test binaries
  bench.sh   17 JCA operations (DH included) (Bench.java) under the strict-dh3072 test policy, and resource
             use: JVM start (small program, 6000 classes), fixed work (CPU, wall, peak RSS),
             and start-up on Java 8, 11, 17, 21, 25 (time, memory, classes, JIT, install)
  flame.sh   async-profiler (Java + native frames), PR agent and no agent
```

The shared tools are in [`bot/`](bot): `watch.py` (watchdog), `speed.py` and `jbench.py`
(speed), `footprint.py` (resource use), `jvmstart.py` (JVM start-up counts), `flame.py` (folded stacks to SVG + PNG + summary), `report.py` (the comment),
`command.py` (parsing `@bisbis ...`).

A suite is just a script that writes JSON into `$OUT`. Run one by hand:

```sh
PR=~/src/lexcipher-openssl BASE=~/src/lexcipher-openssl-main OUT=/tmp/r ROUNDS=3 \
  lexcipher-openssl/bench.sh
BISBIS_COMMAND=bench python3 bot/report.py /tmp/r > comment.md
```

## Adding bisbis to a repository

1. Add a folder named after the repository with `setup.sh` and the suite scripts (and a
   `container` file with an image reference if the suites should run in a container).
2. Copy [`examples/caller.yml`](examples/caller.yml) to `.github/workflows/bisbis.yml` there
   and merge it to `main` (GitHub runs comment-triggered workflows from the default branch).
   The caller pins this repository by commit SHA (`uses: ...bisbis.yml@<sha> # main`), and
   the workflow checks out the suites at that same commit. To roll out a new bisbis, bump the
   SHA in the caller (Renovate does it).

## Security

A comment makes bisbis run code from a pull request, so:

- only `OWNER`, `MEMBER` and `COLLABORATOR` comments are honoured;
- the job that runs the pull request's code has a read-only token, no secrets, and no
  persisted git credentials;
- the GitHub App token is created only in the jobs that read the comment and write the
  answer, and they never check out or run the pull request.

## Identity

The replies come from the **bisbis** GitHub App (`lexcipher-bisbis[bot]`, App ID 6140139, Client ID `Iv23li7sQ8nRjeyeZ4mP`) when the organization has
the `BISBIS_CLIENT_ID` and `BISBIS_PRIVATE_KEY` secrets (per repository); without them they come from
`github-actions[bot]` and flamegraphs stay in the run's artifacts.

App settings: avatar [`assets/bisbis-512.png`](assets/bisbis-512.png); repository
permissions *Issues*, *Pull requests*: read and write, *Contents*: read and write (for the
Pages branch of this repository only); installed on the lexcipher-sec repositories that use
bisbis.

## Artwork

[`assets/`](assets): the full cat (`bisbis.svg`, `-paper`, `-reverse`), the inked head
(`bisbis-mark.svg`), a geometric head for small sizes (`bisbis-mark-solid.svg`) and the
avatars (`bisbis-avatar.svg`, `bisbis-512.png`, `bisbis-128.png`). Same pen and palette as the
lexcipher-sec owl: ink `#151515`, paper `#FBF8F1`, seal red `#B3261E`.

## License

[Apache-2.0](LICENSE)
