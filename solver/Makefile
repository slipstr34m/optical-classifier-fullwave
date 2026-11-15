# Build the full-wave solver.  On CARC: module purge; module load usc  (gcc + Open MPI), then make.
CC = mpicc
CFLAGS = -O3 -march=native -ffast-math -fno-finite-math-only -std=c11 -Wall -Wextra
wave3d: wave3d.c
	$(CC) $(CFLAGS) -o $@ $< -lm
clean:
	rm -f wave3d
