// Runs when the library is loaded into the app under test, before the app's own code.
extern void slim_app_start(void);
__attribute__((constructor)) static void start(void) { slim_app_start(); }
