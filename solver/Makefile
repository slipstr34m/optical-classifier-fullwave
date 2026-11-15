# Build the full-wave solver.  On CARC: module purge; module load usc  (gcc + Open MPI), then make.
# No -ffast-math and no fused multiply-add: the output is then bit-identical for every domain decomposition
# (with -ffast-math the vectorised part of a row and its leftover cells round differently, so splitting x
# changed the last bits).
CC = mpicc
GIT_REV := $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)
CFLAGS = -O3 -march=native -ffp-contract=off -std=c11 -Wall -Wextra -DGIT_REV='"$(GIT_REV)"'
wave3d: wave3d.c
	$(CC) $(CFLAGS) -o $@ $< -lm
clean:
	rm -f wave3d
