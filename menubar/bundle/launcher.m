/* App wrapper: starts the Python menu-bar app as a child process and stays as the app macOS knows.
 *
 * Being a real app (not a script) makes macOS ask for microphone/accessibility permission for
 * "Telugu Voice Prompt" itself; the Python child inherits those permissions.
 * Because macOS talks to this wrapper, it passes on what the child needs:
 *   - opening the app again (Finder, Dock, Launchpad) -> a "show window" notification to the child
 *   - quitting (menu, logout, kill)                   -> SIGTERM to the child
 * and it exits with the child. */
#import <Cocoa/Cocoa.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>

#ifndef TVP_ROOT
#error "build with -DTVP_ROOT=\"/path/to/Telugu Voice Prompt\""
#endif

static NSString *const kShowWindow = @"local.telugu-voice-prompt.show-window";
extern char **environ;
static pid_t child = 0;

@interface Wrapper : NSObject <NSApplicationDelegate>
@end

@implementation Wrapper
- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
    [[NSDistributedNotificationCenter defaultCenter] postNotificationName:kShowWindow
                                                                   object:nil
                                                                 userInfo:nil
                                                       deliverImmediately:YES];
    return NO;
}

- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)app {
    if (child > 0) kill(child, SIGTERM);
    return NSTerminateNow;
}
@end

/* Under ARC a dispatch source is released (and stops firing) when nothing holds it: keep them here. */
static dispatch_source_t signal_sources[3];
static int signal_count = 0;

static void watch_signal(int sig) {
    signal(sig, SIG_IGN);
    dispatch_source_t source = dispatch_source_create(DISPATCH_SOURCE_TYPE_SIGNAL, sig, 0, dispatch_get_main_queue());
    dispatch_source_set_event_handler(source, ^{ if (child > 0) kill(child, sig); });
    dispatch_resume(source);
    signal_sources[signal_count++] = source;
}

int main(void) {
    @autoreleasepool {
        char python[4096], log[4096];
        snprintf(python, sizeof python, "%s/.venv-menubar/bin/python", TVP_ROOT);
        snprintf(log, sizeof log, "%s/logs/menubar.log", TVP_ROOT);
        if (chdir(TVP_ROOT) != 0) return 1;

        posix_spawn_file_actions_t files;
        posix_spawn_file_actions_init(&files);
        posix_spawn_file_actions_addopen(&files, 1, log, O_WRONLY | O_CREAT | O_APPEND, 0644);
        posix_spawn_file_actions_adddup2(&files, 1, 2);
        char *args[] = {python, "-m", "menubar", NULL};
        if (posix_spawn(&child, python, &files, NULL, args, environ) != 0) return 1;

        watch_signal(SIGTERM);
        watch_signal(SIGINT);
        watch_signal(SIGHUP);
        dispatch_source_t exited = dispatch_source_create(DISPATCH_SOURCE_TYPE_PROC, (uintptr_t)child,
                                                          DISPATCH_PROC_EXIT, dispatch_get_main_queue());
        dispatch_source_set_event_handler(exited, ^{
            int status = 0;
            waitpid(child, &status, 0);
            exit(WIFEXITED(status) ? WEXITSTATUS(status) : 1);
        });
        dispatch_resume(exited);

        NSApplication *app = [NSApplication sharedApplication];
        Wrapper *wrapper = [Wrapper new];
        app.delegate = wrapper;
        [app run];
    }
    return 0;
}
