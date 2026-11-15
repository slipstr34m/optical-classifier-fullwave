/* wave3d — parallel full-wave solver for one colour of light in a 3-D block of polymer and air.
 *
 * Equation: the scalar wave equation  u_tt + sigma u_t = (c/n(x))^2 lap(u) + source,  driven at one frequency
 * until it settles; the settled field is the solution of the scalar Helmholtz equation, reflections included.
 * (Scalar = one colour, no polarisation.  Units: wavelength in air = 1, speed of light in air = 1.)
 *
 * Numerics: finite differences, 4th order in space (13-point stencil), 2nd order leapfrog in time.  The time
 * step is chosen so that one period is exactly P steps AND the numerical wavelength in air along a grid axis
 * is exactly 1.  Absorbing "sponge" layers surround the domain.
 *
 * Parallelism: 3-D domain decomposition with MPI (Cartesian topology, halo of two cells, six face exchanges
 * per step).  The arithmetic per cell does not depend on the decomposition, so results are bit-identical for
 * any number of ranks.
 *
 * Geometry (shared with the cheap one-way model in src/carved_light/oneway.py): a coarse grid of N x N cells
 * of half a wavelength; planes  source | gap_in | S block layers | gap_out | detector, all in coarse cells.
 * Each coarse cell is r x r x r fine cells.  Coarse sample i sits at the centre of coarse cell i.
 *
 * Output <out>.field: header (int32 N, int32 M+1) then complex64 A[m][j][i]: the settled complex amplitude
 * sampled on the coarse grid on every coarse plane m = 0 (source plane) .. M (detector plane), with the
 * convention  u(t) = Re[A exp(-i w t)].  Output <out>.json: run facts and timings.
 */
#define _DEFAULT_SOURCE /* M_PI under gcc -std=c11 */
#include <math.h>
#include <mpi.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
#define H 2 /* halo width */
#define SPONGE_Z_WAVELENGTHS 3.0
#define SPONGE_XY_COARSE 8 /* lateral sponge = the 8 coarse cells the one-way model also absorbs in */

static int N, S, GIN, GOUT, R = 4, PSTEPS = 0, SETTLE = 0, WINDOW = 4, VOLUME = 1;
static int pix = -1, pixn = 14, pixsize = 2;
static const char *devfile = NULL, *ampfile = NULL, *outprefix = "out";
static double n_poly = 1.5, n_low = 1.0;   /* block cells: bit 1 = n_poly, bit 0 = n_low; outside the block: air */

static int NX, NY, NZ, KS, M;          /* global fine grid, source plane, number of coarse steps */
static int nx, ny, nz, ox, oy, oz;     /* local size and offset */
static int sx, sy;                     /* strides */
static MPI_Comm cart;
static int nbr[6];
static float *u, *p;
static unsigned char *mask;
static float *ax, *ay, *az;
static double t_halo = 0, t_update = 0, t_accum = 0;

#define IDX(k, j, i) (((size_t)((k) + H) * sy + ((j) + H)) * sx + (i) + H)

static void die(const char *m) { fprintf(stderr, "wave3d: %s\n", m); MPI_Abort(MPI_COMM_WORLD, 1); }

static void exchange(float *f) {
    double t0 = MPI_Wtime();
    static float *sb = NULL, *rb = NULL;
    static size_t cap = 0;
    size_t need = (size_t)H * ((size_t)(ny + 2 * H) * (nz + 2 * H) + (size_t)(nx + 2 * H) * (nz + 2 * H) + (size_t)(nx + 2 * H) * (ny + 2 * H));
    if (cap < need) { sb = realloc(sb, need * sizeof(float)); rb = realloc(rb, need * sizeof(float)); cap = need; }
    /* x faces, then y faces (including the x halos just filled), then z faces: no separate corner messages */
    for (int dim = 0; dim < 3; dim++) {
        for (int dir = 0; dir < 2; dir++) {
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
            MPI_Sendrecv(sb, (int)cnt, MPI_FLOAT, dst, dim, rb, (int)cnt, MPI_FLOAT, src, dim, cart, MPI_STATUS_IGNORE);
            c = 0;
            if (src != MPI_PROC_NULL) {
                if (dim == 0) for (int k = klo; k < khi; k++) for (int j = jlo; j < jhi; j++) for (int a = 0; a < H; a++) f[IDX(k, j, recv0 + a)] = rb[c++];
                if (dim == 1) for (int k = klo; k < khi; k++) for (int a = 0; a < H; a++) for (int i = ilo; i < ihi; i++) f[IDX(k, recv0 + a, i)] = rb[c++];
                if (dim == 2) for (int a = 0; a < H; a++) for (int j = jlo; j < jhi; j++) for (int i = ilo; i < ihi; i++) f[IDX(recv0 + a, j, i)] = rb[c++];
            }
        }
    }
    t_halo += MPI_Wtime() - t0;
}

static void sponge(float *a, int n, int off, int NG, int width, double sigmax_dt_half) {
    for (int i = 0; i < n; i++) {
        int g = i + off, d = 0;
        if (g < width) d = width - g; else if (g >= NG - width) d = g - (NG - width) + 1;
        double x = (double)d / width;
        a[i] = (float)(sigmax_dt_half * x * x);
    }
}

int main(int argc, char **argv) {
    MPI_Init(&argc, &argv);
    int rank, np;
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
        else die("unknown option");
    }
    if (!devfile) die("usage: wave3d --dev device.bin (--amp amp.f32 | --pixel p) [--r 4] [--out prefix] ...");
    if (R < 2 || R % 2) die("--r must be even and at least 2");

    /* ---- device: header (N, S, gap_in, gap_out) then S*N*N bits, most significant bit first ---- */
    int hdr[4];
    unsigned char *bits = NULL;
    size_t nbits = 0;
    if (rank == 0) {
        FILE *f = fopen(devfile, "rb");
        if (!f || fread(hdr, sizeof(int), 4, f) != 4) die("cannot read device header");
        nbits = (size_t)hdr[1] * hdr[0] * hdr[0];
        bits = malloc((nbits + 7) / 8);
        if (fread(bits, 1, (nbits + 7) / 8, f) != (nbits + 7) / 8) die("device file too short");
        fclose(f);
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
    double path = GIN / 2.0 + S / 2.0 * n_poly + GOUT / 2.0;
    if (!SETTLE) SETTLE = (int)ceil(2.0 * path) + 10;
    int nsteps = (SETTLE + 2 * WINDOW) * PSTEPS;

    int dims[3] = {0, 0, 0}, per[3] = {0, 0, 0}, coords[3];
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
    int z0 = KS + GIN * R, z1 = KS + (GIN + S) * R;
    for (int k = 0; k < nz; k++) {
        int gk = k + oz;
        if (gk < z0 || gk >= z1) continue;
        int s = (gk - z0) / R;
        for (int j = 0; j < ny; j++) for (int i = 0; i < nx; i++) {
            size_t b = ((size_t)s * N + (j + oy) / R) * N + (i + ox) / R;
            mask[((size_t)k * ny + j) * nx + i] = 1 + ((bits[b >> 3] >> (7 - (b & 7))) & 1);
        }
    }
    free(bits);
    /* update coefficients (c dt / h)^2 / n^2.  The polymer value is tuned the same way as the time step: the
       numerical wavelength inside polymer, along a grid axis, is exactly 1 / n_poly. */
    float ctab[3];
    double nidx[3] = {1.0, n_low, n_poly};
    for (int q = 0; q < 3; q++) {
        double kq = nidx[q] * k0, K4q = ((16.0 / 3) * pow(sin(kq * h / 2), 2) - (1.0 / 3) * pow(sin(kq * h), 2)) / (h * h);
        ctab[q] = (float)(4 * pow(sin(M_PI / PSTEPS), 2) / (h * h * K4q));
    }

    /* ---- sheet source that launches exactly the field "amp" forward: spectrum times -2 i kz ---- */
    int have_src = KS >= oz && KS < oz + nz;
    float *Sr = NULL, *Si = NULL;
    double power_in = 0;
    for (int i = 0; i < N * N; i++) power_in += amp[i] * amp[i];
    if (have_src) {
        double *Fr = calloc((size_t)N * N, sizeof(double)), *Fi = calloc((size_t)N * N, sizeof(double));
        double *Tr = calloc((size_t)N * N, sizeof(double)), *Ti = calloc((size_t)N * N, sizeof(double));
        for (int j = 0; j < N; j++) for (int kx = 0; kx < N; kx++) {      /* transform rows */
            double sr = 0, si = 0;
            for (int i = 0; i < N; i++) { double a = -2 * M_PI * kx * i / N; sr += amp[j * N + i] * cos(a); si += amp[j * N + i] * sin(a); }
            Tr[j * N + kx] = sr; Ti[j * N + kx] = si;
        }
        for (int ky = 0; ky < N; ky++) for (int kx = 0; kx < N; kx++) {   /* transform columns, apply -2 i kz */
            double sr = 0, si = 0;
            for (int j = 0; j < N; j++) { double a = -2 * M_PI * ky * j / N, c = cos(a), s = sin(a); sr += Tr[j * N + kx] * c - Ti[j * N + kx] * s; si += Tr[j * N + kx] * s + Ti[j * N + kx] * c; }
            double fx = (kx < N / 2 ? kx : kx - N) / (N * 0.5), fy = (ky < N / 2 ? ky : ky - N) / (N * 0.5), arg = 1 - fx * fx - fy * fy;
            double kz = arg > 0 ? k0 * sqrt(arg) : 0;
            Fr[ky * N + kx] = 2 * kz * si; Fi[ky * N + kx] = -2 * kz * sr;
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
        for (int j = 0; j < ny; j++) {
            double eta = (j + oy + 0.5) / R - 0.5;
            for (int ky = 0; ky < N; ky++) {
                double a = 2 * M_PI * (ky < N / 2 ? ky : ky - N) * eta / N, c = cos(a), s = sin(a);
                for (int i = 0; i < nx; i++) { Sr[j * nx + i] += (float)(scale * (Gr[ky * nx + i] * c - Gi[ky * nx + i] * s)); Si[j * nx + i] += (float)(scale * (Gr[ky * nx + i] * s + Gi[ky * nx + i] * c)); }
            }
        }
        free(Fr); free(Fi); free(Tr); free(Ti); free(Gr); free(Gi);
    }

    /* ---- coarse sample points owned by this rank ---- */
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
    float *acc[2][2];
    for (int a = 0; a < 2; a++) for (int b = 0; b < 2; b++) acc[a][b] = calloc(nsamp + 1, sizeof(float));
    const float wq[4] = {-1.0f / 16, 9.0f / 16, 9.0f / 16, -1.0f / 16};   /* cubic interpolation to the midpoint */

    if (rank == 0)
        printf("wave3d: grid %d x %d x %d = %.3g cells, %d ranks (%d x %d x %d), r %d, %d steps per period, dt/h %.4f, %d steps\n",
               NX, NY, NZ, (double)NX * NY * NZ, np, dims[2], dims[1], dims[0], R, PSTEPS, dt / h, nsteps), fflush(stdout);

    /* ---- time loop ---- */
    const float c1 = 4.0f / 3, c2 = -1.0f / 12, c0 = -7.5f;
    int win0 = SETTLE * PSTEPS;
    double tstart = MPI_Wtime();
    for (int n = 0; n < nsteps; n++) {
        exchange(u);
        double t = n * dt, t0 = MPI_Wtime();
        if (n >= win0) {                                        /* running Fourier projection onto exp(+i w t) */
            int wi = (n - win0) / (WINDOW * PSTEPS);
            float cr = (float)(2.0 / (WINDOW * PSTEPS) * cos(w * t)), ci = (float)(2.0 / (WINDOW * PSTEPS) * sin(w * t));
            float *ar = acc[wi][0], *ai = acc[wi][1];
            for (size_t q = 0; q < nsamp; q++) {
                float v = 0;
                for (int a = 0; a < 4; a++) for (int b = 0; b < 4; b++) v += wq[a] * wq[b] * u[sbase[q] + (ptrdiff_t)(a - 2) * sx + (b - 2)];
                ar[q] += cr * v; ai[q] += ci * v;
            }
        }
        double t1 = MPI_Wtime();
        t_accum += t1 - t0;
        const ptrdiff_t dj = sx, dk = (ptrdiff_t)sx * sy;
        for (int k = 0; k < nz; k++) {
            for (int j = 0; j < ny; j++) {
                const float *uu = u + IDX(k, j, 0);
                float *pp = p + IDX(k, j, 0);
                const unsigned char *mm = mask + ((size_t)k * ny + j) * nx;
                float base = az[k] + ay[j];
                for (int i = 0; i < nx; i++) {
                    float lap = c0 * uu[i] + c1 * (uu[i - 1] + uu[i + 1] + uu[i - dj] + uu[i + dj] + uu[i - dk] + uu[i + dk])
                              + c2 * (uu[i - 2] + uu[i + 2] + uu[i - 2 * dj] + uu[i + 2 * dj] + uu[i - 2 * dk] + uu[i + 2 * dk]);
                    float a = base + ax[i];
                    pp[i] = (2.0f * uu[i] - (1.0f - a) * pp[i] + ctab[mm[i]] * lap) / (1.0f + a);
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

    /* ---- gather the coarse samples on rank 0 ---- */
    float *loc = calloc(ncoarse * 2, sizeof(float)), *glob = rank == 0 ? calloc(ncoarse * 2, sizeof(float)) : NULL;
    double diff_loc[2] = {0, 0}, diff[2], tl[3] = {t_halo, t_update, t_accum}, tg[3];
    for (size_t q = 0; q < nsamp; q++) {
        loc[2 * sglob[q]] = acc[1][0][q]; loc[2 * sglob[q] + 1] = acc[1][1][q];
        if (sglob[q] >= (size_t)M * N * N) {                    /* detector plane: change between the two windows */
            double dr = acc[1][0][q] - acc[0][0][q], di = acc[1][1][q] - acc[0][1][q];
            diff_loc[0] += dr * dr + di * di; diff_loc[1] += (double)acc[1][0][q] * acc[1][0][q] + (double)acc[1][1][q] * acc[1][1][q];
        }
    }
    MPI_Reduce(loc, glob, (int)(ncoarse * 2), MPI_FLOAT, MPI_SUM, 0, cart);
    MPI_Reduce(diff_loc, diff, 2, MPI_DOUBLE, MPI_SUM, 0, cart);
    MPI_Reduce(tl, tg, 3, MPI_DOUBLE, MPI_SUM, 0, cart);
    if (rank == 0) {
        char name[1024];
        snprintf(name, sizeof name, "%s.field", outprefix);
        FILE *f = fopen(name, "wb");
        if (!f) die("cannot write output");
        int oh[2] = {N, M + 1 - m_lo};
        fwrite(oh, sizeof(int), 2, f);
        fwrite(glob + 2 * (size_t)m_lo * N * N, sizeof(float), 2 * (size_t)(M + 1 - m_lo) * N * N, f);
        fclose(f);
        double rate = (double)NX * NY * NZ * nsteps / wall, unsettled = sqrt(diff[0] / (diff[1] > 0 ? diff[1] : 1));
        snprintf(name, sizeof name, "%s.json", outprefix);
        f = fopen(name, "w");
        fprintf(f, "{\"N\": %d, \"S\": %d, \"gap_in\": %d, \"gap_out\": %d, \"r\": %d, \"steps_per_period\": %d, \"settle_periods\": %d, "
                   "\"window_periods\": %d, \"grid\": [%d, %d, %d], \"cells\": %.0f, \"steps\": %d, \"ranks\": %d, \"dims_xyz\": [%d, %d, %d], "
                   "\"wall_s\": %.3f, \"cell_updates_per_s\": %.4g, \"halo_frac\": %.4f, \"accum_frac\": %.4f, \"window_change\": %.3e, "
                   "\"power_in\": %.6f, \"pixel\": %d, \"n_poly\": %.4f, \"n_low\": %.4f}\n",
                N, S, GIN, GOUT, R, PSTEPS, SETTLE, WINDOW, NX, NY, NZ, (double)NX * NY * NZ, nsteps, np, dims[2], dims[1], dims[0],
                wall, rate, tg[0] / (tg[0] + tg[1] + tg[2]), tg[2] / (tg[0] + tg[1] + tg[2]), unsettled, power_in, pix, n_poly, n_low);
        fclose(f);
        printf("wave3d: %.1f s, %.3g cell updates per second, halo exchange %.1f%% of time, change between last two windows %.2e\n",
               wall, rate, 100 * tg[0] / (tg[0] + tg[1] + tg[2]), unsettled);
    }
    MPI_Finalize();
    return 0;
}
