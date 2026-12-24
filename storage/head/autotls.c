// One TLS 1.3 connection on a raw USB tty. The launcher changes into a
// private, disposable directory in RAM before starting this process.
#include <openssl/evp.h>
#include <openssl/ssl.h>
#include <openssl/x509.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

#define require(x) do { if (!(x)) _exit(1); } while (0)

// D11 (v0.11): the Head appends its clock to the text it signs. Nothing
// is signed before this session has proven the pinned certificate.
#ifdef D11
#define LEVEL "D11"
#define NAMESPACE "dullahan-v11-boot"
#else
#define LEVEL "D7"
#define NAMESPACE "dullahan-v07-boot"
#endif

static void save(const char *name, const void *p, size_t len) {
    FILE *out = fopen(name, "wx");
    require(out && fwrite(p, 1, len, out) == len && fclose(out) == 0);
}

// Stable, self-signed leaf. The Head pins the entire DER certificate at
// physical enrollment. Neither endpoint needs a CA or a working RTC.
static X509 *certificate(EVP_PKEY *key) {
    X509 *x = X509_new();
    require(x && X509_set_version(x, 2) && ASN1_INTEGER_set(X509_get_serialNumber(x), 1));
    require(ASN1_TIME_set_string(X509_getm_notBefore(x), "240101000000Z"));
    require(ASN1_TIME_set_string(X509_getm_notAfter(x), "491231235959Z"));
    X509_NAME *name = X509_NAME_new();
    require(name && X509_NAME_add_entry_by_txt(name, "CN", MBSTRING_ASC,
            (const unsigned char *)"Dullahan Body", -1, -1, 0));
    require(X509_set_subject_name(x, name) && X509_set_issuer_name(x, name) && X509_set_pubkey(x, key));
    require(X509_sign(x, key, NULL) > 0);
    return x;
}

static void receive(SSL *tls, void *buf, size_t len) {
    unsigned char *p = buf;
    while (len) {
        size_t n;
        require(SSL_read_ex(tls, p, len, &n) == 1 && n > 0);
        p += n;
        len -= n;
    }
}

int main(int argc, char **argv) {
    alarm(40);
    unsigned char seed[32];
    FILE *in = fopen("seed", "r");
    require(in);
    for (size_t i = 0; i < sizeof seed; ++i) require(fscanf(in, "%2hhx", &seed[i]) == 1);
    require(fgetc(in) == EOF);
    fclose(in);
    EVP_PKEY *key = EVP_PKEY_new_raw_private_key(EVP_PKEY_ED25519, NULL, seed, sizeof seed);
    require(key);
    X509 *cert = certificate(key);
    if (argc == 2 && !strcmp(argv[1], "pin")) {
        unsigned char hash[EVP_MAX_MD_SIZE];
        unsigned int len;
        require(X509_digest(cert, EVP_sha256(), hash, &len) && len == 32);
        printf("PIN ");
        for (unsigned i = 0; i < len; ++i) printf("%02x", hash[i]);
        return puts("") < 0;
    }
    require(argc == 3 && strlen(argv[1]) == 64 && strlen(argv[2]) == 68);
    SSL_CTX *ctx = SSL_CTX_new(TLS_server_method());
    require(ctx && SSL_CTX_set_min_proto_version(ctx, TLS1_3_VERSION));
    require(SSL_CTX_set_num_tickets(ctx, 0));
    require(SSL_CTX_use_certificate(ctx, cert) && SSL_CTX_use_PrivateKey(ctx, key));
    SSL *tls = SSL_new(ctx);
    require(tls && SSL_set_rfd(tls, 0) && SSL_set_wfd(tls, 1));
    require(write(1, "TLS\n", 4) == 4 && SSL_accept(tls) == 1);
    char challenge[160];
    int n = snprintf(challenge, sizeof challenge, LEVEL " %s %s boot\n", argv[1], argv[2]);
    require(n > 0 && (size_t)n < sizeof challenge);
#ifdef D11
    require(SSL_write(tls, challenge, n) == n);
    char when[11] = {0};
    receive(tls, when, 10);
    require(strspn(when, "0123456789") == 10);
    // The launcher reads this only after the signature below verifies.
    save("time", when, 10);
    n = snprintf(challenge, sizeof challenge, LEVEL " %s %s boot %s\n", argv[1], argv[2], when);
    require(n > 0 && (size_t)n < sizeof challenge);
    save("challenge", challenge, n);
#else
    save("challenge", challenge, n);
    require(SSL_write(tls, challenge, n) == n);
#endif
    unsigned char size[2], sig[768];
    receive(tls, size, 2);
    unsigned len = 256u * size[0] + size[1];
    require(len > 0 && len <= sizeof sig);
    receive(tls, sig, len);
    save("sig", sig, len);
    pid_t child = fork();
    require(child >= 0);
    if (!child) {
        require(freopen("challenge", "r", stdin) && freopen("/dev/null", "w", stdout));
        execl("/lib/ld-linux-aarch64.so.1", "ld", "--library-path", "/lib", "/lib/ssh-keygen",
              "-Y", "verify", "-f", "allowed", "-I", "head", "-n", NAMESPACE,
              "-s", "sig", (char *)NULL);
        _exit(1);
    }
    int status;
    require(waitpid(child, &status, 0) == child && WIFEXITED(status) && !WEXITSTATUS(status));
    require(SSL_write(tls, "KEY\n", 4) == 4);
    char secret[65] = {0};
    receive(tls, secret, 64);
    require(strspn(secret, "0123456789abcdef") == 64);
    save("payload", secret, 64);
    require(SSL_write(tls, "OK\n", 3) == 3);
    return 0;
}
