// Runs when the library is loaded into the UI test runner, before the test bundle. With `--without all` it isn't loaded.
extern void slim_runner_start(void);
__attribute__((constructor)) static void start(void) { slim_runner_start(); }
