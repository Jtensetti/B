/* Exec this small process before forking to avoid inheriting the Python
   driver's resident pages in the measured child's Linux RSS high-water mark. */
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int fail(const char *operation) {
    perror(operation);
    return 125;
}

int main(int argc, char **argv) {
    int first = argc == 4 && !strcmp(argv[3], "--first-answer");
    if (argc != 3 && !first) return 125;
    int channel[2];
    if (first && pipe(channel)) return fail("pipe");

    struct timespec start, end, answer;
    if (clock_gettime(CLOCK_MONOTONIC, &start)) return fail("clock_gettime");
    pid_t pid = fork();
    if (pid < 0) return fail("fork");
    if (pid == 0) {
        if (first) {
            close(channel[0]);
            if (dup2(channel[1], STDOUT_FILENO) < 0) _exit(fail("dup2"));
            close(channel[1]);
        }
        execl(argv[2], argv[2], (char *)NULL);
        _exit(fail("exec"));
    }

    if (first) {
        close(channel[1]);
        FILE *input = fdopen(channel[0], "r");
        if (!input) return fail("fdopen");
        char *line = NULL;
        size_t capacity = 0;
        ssize_t length = getline(&line, &capacity, input);
        if (clock_gettime(CLOCK_MONOTONIC, &answer)) return fail("clock_gettime");
        while (length > 0) {
            if (fwrite(line, 1, length, stdout) != (size_t)length) return fail("write");
            length = getline(&line, &capacity, input);
        }
        free(line);
        if (ferror(input) || fclose(input)) return fail("read");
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
    int wrote;
    if (first) {
        long ns = (answer.tv_sec - start.tv_sec) * 1000000000L + answer.tv_nsec - start.tv_nsec;
        wrote = fprintf(metrics, "%ld %ld %ld\n", ns, usage.ru_maxrss, (long)pid);
    } else {
        wrote = fprintf(metrics, "%.9f %ld\n", ms, usage.ru_maxrss);
    }
    if (fclose(metrics) || wrote < 0) return fail("write metrics");

    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
    return 125;
}
