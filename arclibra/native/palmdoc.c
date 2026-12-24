/* PalmDOC (LZ77) decompressor. Returns bytes written, or -1 on corrupt input. */
#include <stddef.h>
#include <string.h>

long palmdoc_decompress(const unsigned char *in, long n, unsigned char *out, long cap)
{
    long i = 0, o = 0;
    while (i < n) {
        unsigned c = in[i++];
        if (c >= 1 && c <= 8) {
            if (i + (long)c > n || o + (long)c > cap) return -1;
            memcpy(out + o, in + i, c);
            i += c; o += c;
        } else if (c < 0x80) {
            if (o >= cap) return -1;
            out[o++] = c;
        } else if (c >= 0xC0) {
            if (o + 2 > cap) return -1;
            out[o++] = ' ';
            out[o++] = c ^ 0x80;
        } else {
            if (i >= n) break;
            c = (c << 8) | in[i++];
            long dist = (c >> 3) & 0x7FF, len = (c & 7) + 3;
            if (dist == 0 || dist > o || o + len > cap) return -1;
            while (len--) { out[o] = out[o - dist]; o++; }
        }
    }
    return o;
}
