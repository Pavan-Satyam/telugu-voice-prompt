/* App wrapper: starts the Python menu-bar app as a child process and waits for it.
 * Being a real app (not a script) makes macOS ask for microphone/accessibility permission for
 * "Telugu Voice Prompt" itself; the Python child inherits those permissions. */
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>
#include <fcntl.h>

#ifndef TVP_ROOT
#error "build with -DTVP_ROOT=\"/path/to/Telugu Voice Prompt\""
#endif

extern char **environ;
static pid_t child = 0;

static void forward(int sig) { if (child > 0) kill(child, sig); }

int main(void) {
    char python[4096], log[4096];
    snprintf(python, sizeof python, "%s/.venv-menubar/bin/python", TVP_ROOT);
    snprintf(log, sizeof log, "%s/logs/menubar.log", TVP_ROOT);
    if (chdir(TVP_ROOT) != 0) return 1;

    posix_spawn_file_actions_t files;
    posix_spawn_file_actions_init(&files);
    posix_spawn_file_actions_addopen(&files, 1, log, O_WRONLY | O_CREAT | O_APPEND, 0644);
    posix_spawn_file_actions_adddup2(&files, 1, 2);

    char *args[] = {python, "-m", "menubar", NULL};
    signal(SIGTERM, forward);
    signal(SIGINT, forward);
    signal(SIGHUP, forward);
    if (posix_spawn(&child, python, &files, NULL, args, environ) != 0) return 1;
    int status = 0;
    while (waitpid(child, &status, 0) < 0) {}
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
