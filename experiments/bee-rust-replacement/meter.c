/* Exec this small process before forking to avoid inheriting the Python
   driver's resident pages in the measured child's Linux RSS high-water mark. */
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int fail(const char *operation) {
    perror(operation);
    return 125;
}

int main(int argc, char **argv) {
    if (argc != 3) return 125;

    struct timespec start, end;
    if (clock_gettime(CLOCK_MONOTONIC, &start)) return fail("clock_gettime");
    pid_t pid = fork();
    if (pid < 0) return fail("fork");
    if (pid == 0) {
        execl(argv[2], argv[2], (char *)NULL);
        _exit(fail("exec"));
    }

    struct rusage usage;
    int status;
    pid_t done;
    do {
        done = wait4(pid, &status, 0, &usage);
    } while (done < 0 && errno == EINTR);
    if (done != pid) return fail("wait4");
    if (clock_gettime(CLOCK_MONOTONIC, &end)) return fail("clock_gettime");
    double ms = (end.tv_sec - start.tv_sec) * 1000.0 + (end.tv_nsec - start.tv_nsec) / 1e6;
    FILE *metrics = fopen(argv[1], "w");
    if (!metrics) return fail("open metrics");
    int wrote = fprintf(metrics, "%.9f %ld\n", ms, usage.ru_maxrss);
    if (fclose(metrics) || wrote < 0) return fail("write metrics");

    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
    return 125;
}
