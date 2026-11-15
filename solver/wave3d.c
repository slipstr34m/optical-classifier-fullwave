/* wave3d — parallel full-wave solver for one colour of light in a 3-D block of polymer and a second material.
 *
 * Equation: the scalar wave equation  u_tt + sigma u_t = (c/n(x))^2 lap(u) + source,  driven at one frequency
 * until it settles; the settled field is the solution of the scalar Helmholtz equation, reflections included.
 * (Scalar = one colour, no polarisation.  Units: wavelength in air = 1, speed of light in air = 1.)
 *
 * Numerics: finite differences, 4th order in space (13-point stencil), 2nd order leapfrog in time.  The time
 * step and the update coefficient of each material are chosen so that one period is exactly P steps AND the
 * numerical wavelength along a grid axis is exact in every material.  Absorbing "sponge" layers surround the
 * domain.  The 4th order holds in uniform regions; at material jumps the scheme is 2nd order.
 *
 * Parallelism: 3-D domain decomposition with MPI (Cartesian topology, halo of two cells, six face exchanges
 * per step).  The arithmetic of a cell depends only on its global position, so the output is bit-identical for
 * any decomposition PROVIDED the compiler is not allowed to re-associate or fuse operations: build with
 * -ffp-contract=off and without -ffast-math (see Makefile; tests/test_carved_light.py checks it).
 *
 * Geometry (shared with the cheap one-way model in src/carved_light/oneway.py): a coarse grid of N x N cells
 * of half a wavelength; planes  input | gap_in | S block layers | gap_out | detector, all in coarse cells.
 * Each coarse cell is r x r x r fine cells.  Coarse sample i sits at the centre of coarse cell i in x and y.
 * In z, coarse plane m lies on the FACE between fine nodes KS + m r - 1 and KS + m r, so block layer s fills
 * exactly the space between planes gap_in + s and gap_in + s + 1.  The sheet source sits on node KS, half a
 * fine cell behind plane 0, and is phased so that the forward wave equals the input on plane 0.
 *
 * Output <out>.field: header (int32 N, int32 planes) then complex64 A[m][j][i]: the settled complex amplitude
 * on the coarse grid for every coarse plane m = 0 .. M (or only plane M, the detector plane, with --volume 0),
 * with the convention  u(t) = Re[A exp(-i w t)].  Plane 0 holds the launched field (the propagating part of
 * the input), not a sample of the source node.  Output <out>.json: run facts and timings.
 */
#define _DEFAULT_SOURCE /* M_PI under gcc -std=c11 */
#include <fenv.h>
#include <math.h>
#include <mpi.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(__x86_64__) || defined(__i386__)
#include <xmmintrin.h>
#endif

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
#ifndef GIT_REV
#define GIT_REV "unknown"
#endif
#define SOLVER_VERSION 2
#define H 2 /* halo width */
#define NWIN 3 /* measurement windows at the end of the run; the last one is the output */
#define SPONGE_Z_WAVELENGTHS 3.0
#define SPONGE_XY_COARSE 8 /* lateral sponge = the 8 coarse cells the one-way model also absorbs in */

static int N, S, GIN, GOUT, R = 4, PSTEPS = 0, SETTLE = 0, WINDOW = 4, VOLUME = 1, BARRIER = 0;
static int pix = -1, pixn = 14, pixsize = 2;
static const char *devfile = NULL, *ampfile = NULL, *outprefix = "out";
static double n_poly = 1.5, n_low = 1.0;   /* block cells: bit 1 = n_poly, bit 0 = n_low; outside the block: air */

static int NX, NY, NZ, KS, M;          /* global fine grid, source node, number of coarse steps */
static int nx, ny, nz, ox, oy, oz;     /* local size and offset */
static int sx, sy;                     /* strides */
static MPI_Comm cart;
static int nbr[6];
static float *u, *p;
static unsigned char *mask;            /* 1 where a block cell is the high-index material, else 0 */
static float *ax, *ay, *az;
static double t_pack = 0, t_mpi = 0, t_wait = 0, t_update = 0, t_accum = 0;

#define IDX(k, j, i) (((size_t)((k) + H) * sy + ((j) + H)) * sx + (i) + H)

static void die(const char *m) { fprintf(stderr, "wave3d: %s\n", m); MPI_Abort(MPI_COMM_WORLD, 1); }

static uint64_t fnv1a(const void *data, size_t n, uint64_t h) {
    const unsigned char *b = data;
    for (size_t i = 0; i < n; i++) { h ^= b[i]; h *= 1099511628211ULL; }
    return h;
}

/* Halo exchange.  Three timers: copying into and out of buffers (pack), the blocking MPI_Sendrecv calls (mpi:
   transfer plus any time spent waiting for a slower neighbour), and, with --barrier 1, an explicit
   MPI_Barrier first (wait), so that the mpi timer is then close to pure transfer. */
static void exchange(float *f) {
    static float *sb = NULL, *rb = NULL;
    static size_t cap = 0;
    size_t need = (size_t)H * ((size_t)(ny + 2 * H) * (nz + 2 * H) + (size_t)(nx + 2 * H) * (nz + 2 * H) + (size_t)(nx + 2 * H) * (ny + 2 * H));
    if (cap < need) { sb = realloc(sb, need * sizeof(float)); rb = realloc(rb, need * sizeof(float)); cap = need; }
    if (BARRIER) { double t0 = MPI_Wtime(); MPI_Barrier(cart); t_wait += MPI_Wtime() - t0; }
    /* x faces, then y faces (including the x halos just filled), then z faces: no separate corner messages */
    for (int dim = 0; dim < 3; dim++) {
        for (int dir = 0; dir < 2; dir++) {
            double t0 = MPI_Wtime();
            int dst = nbr[2 * dim + dir], src = nbr[2 * dim + 1 - dir];
            int n = dim == 0 ? nx : dim == 1 ? ny : nz;
            int send0 = dir ? n - H : 0, recv0 = dir ? -H : n;
            int klo = -H, khi = nz + H, jlo = -H, jhi = ny + H, ilo = -H, ihi = nx + H;
            if (dim == 0) { klo = 0; khi = nz; jlo = 0; jhi = ny; }
            if (dim == 1) { klo = 0; khi = nz; }
            size_t c = 0;
            if (dst != MPI_PROC_NULL) {
                if (dim == 0) for (int k = klo; k < khi; k++) for (int j = jlo; j < jhi; j++) for (int a = 0; a < H; a++) sb[c++] = f[IDX(k, j, send0 + a)];
                if (dim == 1) for (int k = klo; k < khi; k++) for (int a = 0; a < H; a++) for (int i = ilo; i < ihi; i++) sb[c++] = f[IDX(k, send0 + a, i)];
                if (dim == 2) for (int a = 0; a < H; a++) for (int j = jlo; j < jhi; j++) for (int i = ilo; i < ihi; i++) sb[c++] = f[IDX(send0 + a, j, i)];
            }
            size_t cnt = dim == 0 ? (size_t)H * (khi - klo) * (jhi - jlo) : dim == 1 ? (size_t)H * (khi - klo) * (ihi - ilo) : (size_t)H * (jhi - jlo) * (ihi - ilo);
            double t1 = MPI_Wtime();
            MPI_Sendrecv(sb, (int)cnt, MPI_FLOAT, dst, dim, rb, (int)cnt, MPI_FLOAT, src, dim, cart, MPI_STATUS_IGNORE);
            double t2 = MPI_Wtime();
            c = 0;
            if (src != MPI_PROC_NULL) {
                if (dim == 0) for (int k = klo; k < khi; k++) for (int j = jlo; j < jhi; j++) for (int a = 0; a < H; a++) f[IDX(k, j, recv0 + a)] = rb[c++];
                if (dim == 1) for (int k = klo; k < khi; k++) for (int a = 0; a < H; a++) for (int i = ilo; i < ihi; i++) f[IDX(k, recv0 + a, i)] = rb[c++];
                if (dim == 2) for (int a = 0; a < H; a++) for (int j = jlo; j < jhi; j++) for (int i = ilo; i < ihi; i++) f[IDX(recv0 + a, j, i)] = rb[c++];
            }
            t_mpi += t2 - t1;
            t_pack += (t1 - t0) + (MPI_Wtime() - t2);
        }
    }
}

/* Wavenumber along z of coarse-grid Fourier component (kx, ky) in air; 0 if it does not propagate. */
static double kz_air(int kx, int ky) {
    double fx = (kx < N / 2 ? kx : kx - N) / (N * 0.5), fy = (ky < N / 2 ? ky : ky - N) / (N * 0.5), arg = 1 - fx * fx - fy * fy;
    return arg > 0 ? 2 * M_PI * sqrt(arg) : 0.0;
}

static void sponge(float *a, int n, int off, int NG, int width, double sigmax_dt_half) {
    for (int i = 0; i < n; i++) {
        int g = i + off, d = 0;
        if (g < width) d = width - g; else if (g >= NG - width) d = g - (NG - width) + 1;
        double x = (double)d / width;
        a[i] = (float)(sigmax_dt_half * x * x);
    }
}

/* One row of the update, cells i0 .. i1-1.  ca + cd * mask is the update coefficient (c dt / h)^2 / n^2 of the
   cell.  The undamped form is the damped form with a = 0, bit for bit (x * 1 and x / 1 are exact), so which
   of the two a cell goes through cannot change the result. */
#define LAP(i) (c0 * uu[i] + c1 * (uu[(i) - 1] + uu[(i) + 1] + uu[(i) - dj] + uu[(i) + dj] + uu[(i) - dk] + uu[(i) + dk]) \
                + c2 * (uu[(i) - 2] + uu[(i) + 2] + uu[(i) - 2 * dj] + uu[(i) + 2 * dj] + uu[(i) - 2 * dk] + uu[(i) + 2 * dk]))
static const float c1 = 4.0f / 3, c2 = -1.0f / 12, c0 = -7.5f;

static void row_free(float *restrict pp, const float *restrict uu, const unsigned char *restrict mm, float ca, float cd,
                     int i0, int i1, ptrdiff_t dj, ptrdiff_t dk) {
    for (int i = i0; i < i1; i++) pp[i] = 2.0f * uu[i] - pp[i] + (ca + cd * (float)mm[i]) * LAP(i);
}

static void row_damped(float *restrict pp, const float *restrict uu, const unsigned char *restrict mm, const float *restrict axx,
                       float base, float ca, float cd, int i0, int i1, ptrdiff_t dj, ptrdiff_t dk) {
    for (int i = i0; i < i1; i++) {
        float a = base + axx[i];
        pp[i] = (2.0f * uu[i] - (1.0f - a) * pp[i] + (ca + cd * (float)mm[i]) * LAP(i)) / (1.0f + a);
    }
}

int main(int argc, char **argv) {
    MPI_Init(&argc, &argv);
    /* Flush denormals to zero: the far edge of the wave front is full of them and they are slow on x86. */
#if defined(__x86_64__) || defined(__i386__)
    _mm_setcsr(_mm_getcsr() | 0x8040);
#elif defined(__APPLE__) && defined(__aarch64__)
    fesetenv(FE_DFL_DISABLE_DENORMS_ENV);
#endif
    int rank, np, want[3] = {0, 0, 0};
    MPI_Comm_rank(MPI_COMM_WORLD, &rank);
    MPI_Comm_size(MPI_COMM_WORLD, &np);
    for (int a = 1; a + 1 < argc; a += 2) {
        if (!strcmp(argv[a], "--dev")) devfile = argv[a + 1];
        else if (!strcmp(argv[a], "--amp")) ampfile = argv[a + 1];
        else if (!strcmp(argv[a], "--out")) outprefix = argv[a + 1];
        else if (!strcmp(argv[a], "--r")) R = atoi(argv[a + 1]);
        else if (!strcmp(argv[a], "--p")) PSTEPS = atoi(argv[a + 1]);
        else if (!strcmp(argv[a], "--settle")) SETTLE = atoi(argv[a + 1]);
        else if (!strcmp(argv[a], "--window")) WINDOW = atoi(argv[a + 1]);
        else if (!strcmp(argv[a], "--volume")) VOLUME = atoi(argv[a + 1]);
        else if (!strcmp(argv[a], "--pixel")) pix = atoi(argv[a + 1]);
        else if (!strcmp(argv[a], "--pixn")) pixn = atoi(argv[a + 1]);
        else if (!strcmp(argv[a], "--pixsize")) pixsize = atoi(argv[a + 1]);
        else if (!strcmp(argv[a], "--npoly")) n_poly = atof(argv[a + 1]);
        else if (!strcmp(argv[a], "--nlow")) n_low = atof(argv[a + 1]);
        else if (!strcmp(argv[a], "--barrier")) BARRIER = atoi(argv[a + 1]);
        else if (!strcmp(argv[a], "--dims")) { if (sscanf(argv[a + 1], "%d,%d,%d", &want[0], &want[1], &want[2]) != 3) die("--dims wants z,y,x (0 = free)"); }
        else die("unknown option");
    }
    if (!devfile) die("usage: wave3d --dev device.bin (--amp amp.f32 | --pixel p) [--r 4] [--out prefix] [--nlow 1.0] [--settle periods] [--volume 0|1] [--dims z,y,x] [--barrier 0|1]");
    if (R < 2 || R % 2) die("--r must be even and at least 2");

    /* ---- device: header (N, S, gap_in, gap_out) then S*N*N bits, most significant bit first ---- */
    int hdr[4];
    unsigned char *bits = NULL;
    size_t nbits = 0;
    uint64_t dev_hash = 0, amp_hash = 0;
    if (rank == 0) {
        FILE *f = fopen(devfile, "rb");
        if (!f || fread(hdr, sizeof(int), 4, f) != 4) die("cannot read device header");
        nbits = (size_t)hdr[1] * hdr[0] * hdr[0];
        bits = malloc((nbits + 7) / 8);
        if (fread(bits, 1, (nbits + 7) / 8, f) != (nbits + 7) / 8) die("device file too short");
        fclose(f);
        dev_hash = fnv1a(bits, (nbits + 7) / 8, fnv1a(hdr, sizeof hdr, 1469598103934665603ULL));
    }
    MPI_Bcast(hdr, 4, MPI_INT, 0, MPI_COMM_WORLD);
    N = hdr[0]; S = hdr[1]; GIN = hdr[2]; GOUT = hdr[3];
    nbits = (size_t)S * N * N;
    if (rank) bits = malloc((nbits + 7) / 8);
    MPI_Bcast(bits, (int)((nbits + 7) / 8), MPI_UNSIGNED_CHAR, 0, MPI_COMM_WORLD);

    /* ---- input: N x N real amplitudes on the coarse grid (file, or one square "pixel" for a basis run) ---- */
    double *amp = calloc((size_t)N * N, sizeof(double));
    if (rank == 0) {
        if (pix >= 0) {
            int o = (N - pixn * pixsize) / 2, pr = pix / pixn, pc = pix % pixn;
            if (pix >= pixn * pixn || o < 0) die("--pixel outside the image");
            for (int a = 0; a < pixsize; a++) for (int b = 0; b < pixsize; b++) amp[(size_t)(o + pr * pixsize + a) * N + o + pc * pixsize + b] = 1.0;
        } else {
            if (!ampfile) die("need --amp or --pixel");
            FILE *f = fopen(ampfile, "rb");
            float *tmp = malloc((size_t)N * N * sizeof(float));
            if (!f || fread(tmp, sizeof(float), (size_t)N * N, f) != (size_t)N * N) die("cannot read amplitude file");
            fclose(f);
            for (size_t i = 0; i < (size_t)N * N; i++) amp[i] = tmp[i];
            free(tmp);
        }
        amp_hash = fnv1a(amp, (size_t)N * N * sizeof(double), 1469598103934665603ULL);
    }
    MPI_Bcast(amp, N * N, MPI_DOUBLE, 0, MPI_COMM_WORLD);

    /* ---- grid and time step ---- */
    M = GIN + S + GOUT;
    int spz = (int)lround(SPONGE_Z_WAVELENGTHS * 2 * R), spxy = SPONGE_XY_COARSE * R;
    KS = spz + R;
    NX = NY = N * R;
    NZ = KS + M * R + R + spz + 1;
    double h = 1.0 / (2 * R), k0 = 2 * M_PI;
    if (!PSTEPS) PSTEPS = 5 * R;
    double K4 = ((16.0 / 3) * pow(sin(k0 * h / 2), 2) - (1.0 / 3) * pow(sin(k0 * h), 2)) / (h * h);
    double dt = 2 * sin(M_PI / PSTEPS) / sqrt(K4), w = 2 * M_PI / (PSTEPS * dt);
    if (dt / h > 0.499) die("time step too large for stability: raise --p");
    /* Default settling: the direct path, plus three round trips of the light inside the block, plus a margin.
       Echoes between the block's faces and off the pockets keep arriving for that long (measured: the field on
       the detector plane is 8% from settled after 90 periods on an air-pocket block, 0.3% after 200). */
    double path = GIN / 2.0 + S / 2.0 * n_poly + GOUT / 2.0;
    if (!SETTLE) SETTLE = (int)ceil(path + 3.0 * S * n_poly) + 10;
    int nsteps = (SETTLE + NWIN * WINDOW) * PSTEPS;

    int dims[3] = {want[0], want[1], want[2]}, per[3] = {0, 0, 0}, coords[3];
    if ((long)(dims[0] ? dims[0] : 1) * (dims[1] ? dims[1] : 1) * (dims[2] ? dims[2] : 1) > np || np % ((dims[0] ? dims[0] : 1) * (dims[1] ? dims[1] : 1) * (dims[2] ? dims[2] : 1)))
        die("--dims does not divide the number of ranks");
    MPI_Dims_create(np, 3, dims);                 /* dims[0] splits z, dims[1] y, dims[2] x */
    MPI_Cart_create(MPI_COMM_WORLD, 3, dims, per, 0, &cart);
    MPI_Comm_rank(cart, &rank);
    MPI_Cart_coords(cart, rank, 3, coords);
    MPI_Cart_shift(cart, 2, 1, &nbr[0], &nbr[1]); /* nbr[0] = -x neighbour, nbr[1] = +x neighbour */
    MPI_Cart_shift(cart, 1, 1, &nbr[2], &nbr[3]);
    MPI_Cart_shift(cart, 0, 1, &nbr[4], &nbr[5]);
    #define SPLIT(NG, P, c, n, o) { o = (int)((long)NG * c / P); n = (int)((long)NG * (c + 1) / P) - o; }
    SPLIT(NZ, dims[0], coords[0], nz, oz) SPLIT(NY, dims[1], coords[1], ny, oy) SPLIT(NX, dims[2], coords[2], nx, ox)
    if (nx < H || ny < H || nz < H) die("subdomain thinner than the halo: use fewer ranks");
    sx = nx + 2 * H; sy = ny + 2 * H;
    size_t ntot = (size_t)sx * sy * (nz + 2 * H);
    u = calloc(ntot, sizeof(float)); p = calloc(ntot, sizeof(float));
    mask = calloc((size_t)nx * ny * nz, 1);
    ax = malloc(nx * sizeof(float)); ay = malloc(ny * sizeof(float)); az = malloc(nz * sizeof(float));
    if (!u || !p || !mask) die("out of memory");

    /* round-trip amplitude attenuation of 1e-5 through each sponge (quadratic profile) */
    double sig_xy = 3 * log(1e5) / (spxy * h), sig_z = 3 * log(1e5) / (spz * h);
    sponge(ax, nx, ox, NX, spxy, sig_xy * dt / 2); sponge(ay, ny, oy, NY, spxy, sig_xy * dt / 2); sponge(az, nz, oz, NZ, spz, sig_z * dt / 2);
    int ix0 = 0, ix1 = nx;                          /* local cells ix0 .. ix1-1 are outside the x sponge */
    while (ix0 < nx && ax[ix0] != 0.0f) ix0++;
    while (ix1 > ix0 && ax[ix1 - 1] != 0.0f) ix1--;
    int z0 = KS + GIN * R, z1 = KS + (GIN + S) * R; /* block = fine nodes z0 .. z1-1: its faces are planes gap_in and gap_in + S */
    for (int k = 0; k < nz; k++) {
        int gk = k + oz;
        if (gk < z0 || gk >= z1) continue;
        int s = (gk - z0) / R;
        for (int j = 0; j < ny; j++) for (int i = 0; i < nx; i++) {
            size_t b = ((size_t)s * N + (j + oy) / R) * N + (i + ox) / R;
            mask[((size_t)k * ny + j) * nx + i] = (bits[b >> 3] >> (7 - (b & 7))) & 1;
        }
    }
    free(bits);
    /* Update coefficients (c dt / h)^2 / n^2, tuned like the time step: the numerical wavelength along a grid
       axis is exactly 1 / n in each material.  A block cell uses c_low + (c_poly - c_low) * mask. */
    float ctab[3];
    double nidx[3] = {1.0, n_low, n_poly};
    for (int q = 0; q < 3; q++) {
        double kq = nidx[q] * k0, K4q = ((16.0 / 3) * pow(sin(kq * h / 2), 2) - (1.0 / 3) * pow(sin(kq * h), 2)) / (h * h);
        ctab[q] = (float)(4 * pow(sin(M_PI / PSTEPS), 2) / (h * h * K4q));
    }
    const float c_air = ctab[0], c_low = ctab[1], c_step = ctab[2] - ctab[1];

    /* ---- spectrum of the input on the coarse grid (every rank: it is cheap) ---- */
    double *Ar = calloc((size_t)N * N, sizeof(double)), *Ai = calloc((size_t)N * N, sizeof(double));
    {
        double *Tr = calloc((size_t)N * N, sizeof(double)), *Ti = calloc((size_t)N * N, sizeof(double));
        for (int j = 0; j < N; j++) for (int kx = 0; kx < N; kx++) {      /* transform rows */
            double sr = 0, si = 0;
            for (int i = 0; i < N; i++) { double a = -2 * M_PI * kx * i / N; sr += amp[j * N + i] * cos(a); si += amp[j * N + i] * sin(a); }
            Tr[j * N + kx] = sr; Ti[j * N + kx] = si;
        }
        for (int ky = 0; ky < N; ky++) for (int kx = 0; kx < N; kx++) {   /* transform columns */
            double sr = 0, si = 0;
            for (int j = 0; j < N; j++) { double a = -2 * M_PI * ky * j / N, c = cos(a), s = sin(a); sr += Tr[j * N + kx] * c - Ti[j * N + kx] * s; si += Tr[j * N + kx] * s + Ti[j * N + kx] * c; }
            Ar[ky * N + kx] = sr; Ai[ky * N + kx] = si;
        }
        free(Tr); free(Ti);
    }

    /* ---- sheet source on node KS that launches the input forward: spectrum times -2 i kz, advanced by half
            a fine cell so that the forward wave equals the input on plane 0 (the face behind the node) ---- */
    int have_src = KS >= oz && KS < oz + nz;
    float *Sr = NULL, *Si = NULL;
    double power_in = 0;
    for (int i = 0; i < N * N; i++) power_in += amp[i] * amp[i];
    if (have_src) {
        double *Fr = calloc((size_t)N * N, sizeof(double)), *Fi = calloc((size_t)N * N, sizeof(double));
        for (int ky = 0; ky < N; ky++) for (int kx = 0; kx < N; kx++) {
            double kz = kz_air(kx, ky), fr0 = 2 * kz * Ai[ky * N + kx], fi0 = -2 * kz * Ar[ky * N + kx], ph = kz * h / 2;
            Fr[ky * N + kx] = fr0 * cos(ph) - fi0 * sin(ph); Fi[ky * N + kx] = fr0 * sin(ph) + fi0 * cos(ph);
        }
        /* evaluate the band-limited source at the fine cell centres of this rank (separable sums) */
        double *Gr = calloc((size_t)N * nx, sizeof(double)), *Gi = calloc((size_t)N * nx, sizeof(double));
        for (int i = 0; i < nx; i++) {
            double xi = (i + ox + 0.5) / R - 0.5;
            for (int kx = 0; kx < N; kx++) {
                double a = 2 * M_PI * (kx < N / 2 ? kx : kx - N) * xi / N, c = cos(a), s = sin(a);
                for (int ky = 0; ky < N; ky++) { Gr[ky * nx + i] += Fr[ky * N + kx] * c - Fi[ky * N + kx] * s; Gi[ky * nx + i] += Fr[ky * N + kx] * s + Fi[ky * N + kx] * c; }
            }
        }
        Sr = calloc((size_t)nx * ny, sizeof(float)); Si = calloc((size_t)nx * ny, sizeof(float));
        double scale = dt * dt / h / ((double)N * N);
        double *rowr = malloc(nx * sizeof(double)), *rowi = malloc(nx * sizeof(double));
        for (int j = 0; j < ny; j++) {
            double eta = (j + oy + 0.5) / R - 0.5;
            for (int i = 0; i < nx; i++) rowr[i] = rowi[i] = 0;
            for (int ky = 0; ky < N; ky++) {
                double a = 2 * M_PI * (ky < N / 2 ? ky : ky - N) * eta / N, c = cos(a), s = sin(a);
                for (int i = 0; i < nx; i++) { rowr[i] += Gr[ky * nx + i] * c - Gi[ky * nx + i] * s; rowi[i] += Gr[ky * nx + i] * s + Gi[ky * nx + i] * c; }
            }
            for (int i = 0; i < nx; i++) { Sr[j * nx + i] = (float)(scale * rowr[i]); Si[j * nx + i] = (float)(scale * rowi[i]); }
        }
        free(Fr); free(Fi); free(Gr); free(Gi); free(rowr); free(rowi);
    }

    /* ---- coarse sample points owned by this rank: plane m is the face below node KS + m r ---- */
    int m_lo = VOLUME ? 0 : M;
    size_t nsamp = 0, ncoarse = (size_t)(M + 1) * N * N;
    size_t *sbase = NULL, *sglob = NULL;
    for (int pass = 0; pass < 2; pass++) {
        size_t c = 0;
        for (int m = m_lo; m <= M; m++) {
            int k = KS + m * R - oz;
            if (k < 0 || k >= nz) continue;
            for (int jc = 0; jc < N; jc++) {
                int j = jc * R + R / 2 - oy;
                if (j < 0 || j >= ny) continue;
                for (int ic = 0; ic < N; ic++) {
                    int i = ic * R + R / 2 - ox;
                    if (i < 0 || i >= nx) continue;
                    if (pass) { sbase[c] = IDX(k, j, i); sglob[c] = ((size_t)m * N + jc) * N + ic; }
                    c++;
                }
            }
        }
        if (!pass) { nsamp = c; sbase = malloc((c + 1) * sizeof(size_t)); sglob = malloc((c + 1) * sizeof(size_t)); }
    }
    float *acc[NWIN][2];
    for (int a = 0; a < NWIN; a++) for (int b = 0; b < 2; b++) acc[a][b] = calloc(nsamp + 1, sizeof(float));
    /* cubic interpolation to the midpoint in all three directions: 4 x 4 x 4 nodes around the sample */
    const float wq[4] = {-1.0f / 16, 9.0f / 16, 9.0f / 16, -1.0f / 16};
    float w64[64];
    ptrdiff_t o64[64];
    for (int c = 0; c < 4; c++) for (int a = 0; a < 4; a++) for (int b = 0; b < 4; b++) {
        w64[(c * 4 + a) * 4 + b] = wq[c] * wq[a] * wq[b];
        o64[(c * 4 + a) * 4 + b] = (ptrdiff_t)(c - 2) * sx * sy + (ptrdiff_t)(a - 2) * sx + (b - 2);
    }

    if (rank == 0)
        printf("wave3d %d (%s): grid %d x %d x %d = %.3g cells, %d ranks (%d x %d x %d in x, y, z), r %d, %d steps per period, dt/h %.4f, "
               "settle %d periods, %d steps\n", SOLVER_VERSION, GIT_REV, NX, NY, NZ, (double)NX * NY * NZ, np, dims[2], dims[1], dims[0], R, PSTEPS,
               dt / h, SETTLE, nsteps), fflush(stdout);

    /* ---- time loop ---- */
    int win0 = SETTLE * PSTEPS;
    const ptrdiff_t dj = sx, dk = (ptrdiff_t)sx * sy;
    double tstart = MPI_Wtime();
    for (int n = 0; n < nsteps; n++) {
        exchange(u);
        double t = n * dt, t0 = MPI_Wtime();
        if (n >= win0) {                                        /* running Fourier projection onto exp(+i w t) */
            int wi = (n - win0) / (WINDOW * PSTEPS);
            float cr = (float)(2.0 / (WINDOW * PSTEPS) * cos(w * t)), ci = (float)(2.0 / (WINDOW * PSTEPS) * sin(w * t));
            float *ar = acc[wi][0], *ai = acc[wi][1];
            for (size_t q = 0; q < nsamp; q++) {
                const float *b = u + sbase[q];
                float v = 0;
                for (int e = 0; e < 64; e++) v += w64[e] * b[o64[e]];
                ar[q] += cr * v; ai[q] += ci * v;
            }
        }
        double t1 = MPI_Wtime();
        t_accum += t1 - t0;
        for (int k = 0; k < nz; k++) {
            int gk = k + oz, inblock = gk >= z0 && gk < z1;
            float ca = inblock ? c_low : c_air, cd = inblock ? c_step : 0.0f;
            for (int j = 0; j < ny; j++) {
                const float *uu = u + IDX(k, j, 0);
                float *pp = p + IDX(k, j, 0);
                const unsigned char *mm = mask + ((size_t)k * ny + j) * nx;
                float base = az[k] + ay[j];
                if (base == 0.0f) {
                    row_damped(pp, uu, mm, ax, base, ca, cd, 0, ix0, dj, dk);
                    row_free(pp, uu, mm, ca, cd, ix0, ix1, dj, dk);
                    row_damped(pp, uu, mm, ax, base, ca, cd, ix1, nx, dj, dk);
                } else {
                    row_damped(pp, uu, mm, ax, base, ca, cd, 0, nx, dj, dk);
                }
            }
        }
        if (have_src) {
            double ramp = t * w / (2 * M_PI) < 4 ? pow(sin(M_PI / 2 * t * w / (2 * M_PI) / 4), 2) : 1.0;
            float cr = (float)(ramp * cos(w * t)), ci = (float)(ramp * sin(w * t));
            int k = KS - oz;
            for (int j = 0; j < ny; j++) { float *pp = p + IDX(k, j, 0); for (int i = 0; i < nx; i++) pp[i] += cr * Sr[j * nx + i] + ci * Si[j * nx + i]; }
        }
        float *tmp = u; u = p; p = tmp;
        t_update += MPI_Wtime() - t1;
    }
    double wall = MPI_Wtime() - tstart;

    /* ---- gather the coarse samples on rank 0.  Every sample has exactly one owner and all other ranks hold
            all-zero bits, so a bitwise OR copies it without touching its bits (a sum would turn -0 into +0). ---- */
    float *loc = calloc(ncoarse * 2, sizeof(float)), *glob = rank == 0 ? calloc(ncoarse * 2, sizeof(float)) : NULL;
    double dl[4] = {0, 0, 0, 0}, dg[4];
    for (size_t q = 0; q < nsamp; q++) {
        loc[2 * sglob[q]] = acc[NWIN - 1][0][q]; loc[2 * sglob[q] + 1] = acc[NWIN - 1][1][q];
        if (sglob[q] >= (size_t)M * N * N) {                    /* detector plane: changes between successive windows */
            for (int v = 0; v < 2; v++) {
                double dr = acc[NWIN - 1 - v][0][q] - acc[NWIN - 2 - v][0][q], di = acc[NWIN - 1 - v][1][q] - acc[NWIN - 2 - v][1][q];
                dl[2 * v] += dr * dr + di * di;
                dl[2 * v + 1] += (double)acc[NWIN - 1 - v][0][q] * acc[NWIN - 1 - v][0][q] + (double)acc[NWIN - 1 - v][1][q] * acc[NWIN - 1 - v][1][q];
            }
        }
    }
    MPI_Reduce(loc, glob, (int)(ncoarse * 2), MPI_UINT32_T, MPI_BOR, 0, cart);
    MPI_Reduce(dl, dg, 4, MPI_DOUBLE, MPI_SUM, 0, cart);
    double tl[5] = {t_pack, t_mpi, t_wait, t_update, t_accum}, tsum[5], tmin[5], tmax[5];
    MPI_Reduce(tl, tsum, 5, MPI_DOUBLE, MPI_SUM, 0, cart);
    MPI_Reduce(tl, tmin, 5, MPI_DOUBLE, MPI_MIN, 0, cart);
    MPI_Reduce(tl, tmax, 5, MPI_DOUBLE, MPI_MAX, 0, cart);
    if (rank == 0) {
        if (m_lo == 0) {                                        /* plane 0 = the launched field: the propagating part of the input */
            double *Tr = calloc((size_t)N * N, sizeof(double)), *Ti = calloc((size_t)N * N, sizeof(double));
            for (int ky = 0; ky < N; ky++) for (int i = 0; i < N; i++) {      /* inverse transform along x */
                double sr = 0, si = 0;
                for (int kx = 0; kx < N; kx++) {
                    if (kz_air(kx, ky) == 0.0) continue;
                    double a = 2 * M_PI * kx * i / N, c = cos(a), sn = sin(a);
                    sr += Ar[ky * N + kx] * c - Ai[ky * N + kx] * sn; si += Ar[ky * N + kx] * sn + Ai[ky * N + kx] * c;
                }
                Tr[ky * N + i] = sr; Ti[ky * N + i] = si;
            }
            for (int j = 0; j < N; j++) for (int i = 0; i < N; i++) {         /* inverse transform along y */
                double sr = 0, si = 0;
                for (int ky = 0; ky < N; ky++) {
                    double a = 2 * M_PI * ky * j / N, c = cos(a), sn = sin(a);
                    sr += Tr[ky * N + i] * c - Ti[ky * N + i] * sn; si += Tr[ky * N + i] * sn + Ti[ky * N + i] * c;
                }
                glob[2 * ((size_t)j * N + i)] = (float)(sr / ((double)N * N)); glob[2 * ((size_t)j * N + i) + 1] = (float)(si / ((double)N * N));
            }
            free(Tr); free(Ti);
        }
        char name[1024];
        snprintf(name, sizeof name, "%s.field", outprefix);
        FILE *f = fopen(name, "wb");
        if (!f) die("cannot write output");
        int oh[2] = {N, M + 1 - m_lo};
        fwrite(oh, sizeof(int), 2, f);
        fwrite(glob + 2 * (size_t)m_lo * N * N, sizeof(float), 2 * (size_t)(M + 1 - m_lo) * N * N, f);
        fclose(f);
        double rate = (double)NX * NY * NZ * nsteps / wall;
        double ch_last = sqrt(dg[0] / (dg[1] > 0 ? dg[1] : 1)), ch_prev = sqrt(dg[2] / (dg[3] > 0 ? dg[3] : 1));
        /* if successive changes shrink by a constant factor, what is still to come is last * ratio / (1 - ratio) */
        double ratio = ch_prev > 0 ? ch_last / ch_prev : 0;
        if (ratio > 0.95) ratio = 0.95;
        double remaining = ch_last * ratio / (1 - ratio), ttot = tsum[0] + tsum[1] + tsum[2] + tsum[3] + tsum[4];
        snprintf(name, sizeof name, "%s.json", outprefix);
        f = fopen(name, "w");
        fprintf(f, "{\"solver_version\": %d, \"git\": \"%s\", \"N\": %d, \"S\": %d, \"gap_in\": %d, \"gap_out\": %d, \"r\": %d, \"steps_per_period\": %d, "
                   "\"settle_periods\": %d, \"window_periods\": %d, \"grid\": [%d, %d, %d], \"cells\": %.0f, \"steps\": %d, \"ranks\": %d, "
                   "\"dims_xyz\": [%d, %d, %d], \"wall_s\": %.3f, \"cell_updates_per_s\": %.4g, "
                   "\"update_s_mean\": %.3f, \"update_s_min\": %.3f, \"update_s_max\": %.3f, \"pack_s_mean\": %.3f, \"mpi_s_mean\": %.3f, "
                   "\"mpi_s_min\": %.3f, \"mpi_s_max\": %.3f, \"wait_s_mean\": %.3f, \"accum_s_mean\": %.3f, \"barrier\": %d, "
                   "\"halo_frac\": %.4f, \"pack_frac\": %.4f, \"mpi_frac\": %.4f, \"wait_frac\": %.4f, \"accum_frac\": %.4f, "
                   "\"window_change\": %.3e, \"window_change_prev\": %.3e, \"remaining_change_estimate\": %.3e, "
                   "\"power_in\": %.6f, \"pixel\": %d, \"n_poly\": %.4f, \"n_low\": %.4f, \"device_hash\": \"%016llx\", \"input_hash\": \"%016llx\"}\n",
                SOLVER_VERSION, GIT_REV, N, S, GIN, GOUT, R, PSTEPS, SETTLE, WINDOW, NX, NY, NZ, (double)NX * NY * NZ, nsteps, np,
                dims[2], dims[1], dims[0], wall, rate,
                tsum[3] / np, tmin[3], tmax[3], tsum[0] / np, tsum[1] / np, tmin[1], tmax[1], tsum[2] / np, tsum[4] / np, BARRIER,
                (tsum[0] + tsum[1] + tsum[2]) / ttot, tsum[0] / ttot, tsum[1] / ttot, tsum[2] / ttot, tsum[4] / ttot,
                ch_last, ch_prev, remaining, power_in, pix, n_poly, n_low, (unsigned long long)dev_hash, (unsigned long long)amp_hash);
        fclose(f);
        printf("wave3d: %.1f s, %.3g cell updates per second; of rank time: update %.1f%%, copy to/from buffers %.1f%%, MPI calls %.1f%%, "
               "barrier wait %.1f%%; change between the last windows %.2e then %.2e\n",
               wall, rate, 100 * tsum[3] / ttot, 100 * tsum[0] / ttot, 100 * tsum[1] / ttot, 100 * tsum[2] / ttot, ch_prev, ch_last);
    }
    MPI_Finalize();
    return 0;
}
