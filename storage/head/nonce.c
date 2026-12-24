// Block until the kernel RNG is ready, including on a cold early boot.
#include <stdio.h>
#include <sys/random.h>

int main(void) {
    unsigned char nonce[32];
    if (getrandom(nonce, sizeof nonce, 0) != sizeof nonce) return 1;
    for (size_t i = 0; i < sizeof nonce; ++i) printf("%02x", nonce[i]);
    return fflush(stdout) != 0;
}
