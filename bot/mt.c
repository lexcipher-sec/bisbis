// bisbis: N threads in one process, each doing HMAC-SHA-256 over 1 KiB (EVP_MAC init + update +
// final per operation) for S seconds; prints "<threads> <ops/s>". Shows lock contention inside
// a provider, which `openssl speed -multi` (separate processes) cannot.
// Build: gcc -O2 -o mt mt.c -lcrypto -lpthread
#include <openssl/evp.h>
#include <openssl/core_names.h>
#include <openssl/params.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static double secs;
static EVP_MAC *mac;

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static void *work(void *arg) {
    long *count = arg;
    unsigned char key[32] = {1}, in[1024] = {2}, out[64];
    size_t outl;
    OSSL_PARAM p[] = {OSSL_PARAM_construct_utf8_string(OSSL_MAC_PARAM_DIGEST, "SHA256", 0),
                      OSSL_PARAM_construct_end()};
    EVP_MAC_CTX *c = EVP_MAC_CTX_new(mac);
    if (!c || !EVP_MAC_init(c, key, sizeof key, p)) { fprintf(stderr, "init failed\n"); exit(1); }
    double end = now() + secs;
    long n = 0;
    while (1) {
        for (int i = 0; i < 64; i++) {
            if (!EVP_MAC_init(c, NULL, 0, NULL) || !EVP_MAC_update(c, in, sizeof in) ||
                !EVP_MAC_final(c, out, &outl, sizeof out)) { fprintf(stderr, "op failed\n"); exit(1); }
        }
        n += 64;
        if (now() >= end) break;
    }
    EVP_MAC_CTX_free(c);
    *count = n;
    return NULL;
}

int main(int argc, char **argv) {
    int threads = argc > 1 ? atoi(argv[1]) : 1;
    secs = argc > 2 ? atof(argv[2]) : 2;
    mac = EVP_MAC_fetch(NULL, "HMAC", NULL);
    if (!mac) { fprintf(stderr, "no HMAC\n"); return 1; }
    pthread_t t[256];
    long c[256] = {0};
    double t0 = now();
    for (int i = 0; i < threads; i++) pthread_create(&t[i], NULL, work, &c[i]);
    long total = 0;
    for (int i = 0; i < threads; i++) { pthread_join(t[i], NULL); total += c[i]; }
    printf("%d %.0f\n", threads, total / (now() - t0));
    return 0;
}
