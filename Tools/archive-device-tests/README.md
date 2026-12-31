# Isolated archive device tests

These sources are connected only by the external test Gradle init script. They
must never be added to a normal application build or used against the production
package `one.axgram.android`.

The instrumentation runner requires `one.axgram.android.stage1` and refuses a
profile with a saved `user` in any account configuration. Tests clear their own
archive databases and preferences. Run them only before signing into the isolated
application. A signed-in `.stage1` profile is now used for live UI validation;
preserve its data and do not run a clearing suite or uninstall it automatically.

The normal repository Debug configuration has the production package identity.
Use the external isolated init script, inspect the APK package/targetPackage with
AAPT before installing, and keep the resulting APK outside the normal release
output folder. Never update the main phone package without a usable backup of its
private data; a copy of its APK does not contain its sessions or databases.

Tests cover file lifetime, actual SQLite migration/account isolation, archive
quotas/recovery, synthetic Ogg/MP4 playback, and edit-history persistence. They do
not establish that Telegram's actual message views and players work. Live checks
must also exercise edits/deletions, restart, cache removal and playback. Use only
explicitly prepared QA messages in Saved Messages; do not send to other people.
Do not activate the camera or microphone to create fixtures automatically.

For an offline check, capture network settings before changing them and restore
them in a `finally` block. Obtain user agreement before disconnecting the phone's
internet. Move only cache files whose hashes match the QA archive, keep the
archive intact, and do not clear unrelated user caches. Check that the ordinary
cache was not recreated by a download before claiming offline playback.
