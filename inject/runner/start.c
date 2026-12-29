// Runs when the library is loaded into the UI test runner, before the test bundle.
extern void slim_runner_start(void);
__attribute__((constructor)) static void start(void) { slim_runner_start(); }
