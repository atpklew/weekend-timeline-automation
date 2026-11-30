WEEKEND TIMELINE AUTOMATION V40.5 - FULL RUNNABLE PROJECT

This is the complete project. Warning acknowledgment has no comment box.
The browser tab and app header display Weekend Timeline without a version.

START
1. Run STOP.bat in the old installation and close its browser tab.
2. Extract WEEKEND_TIMELINE_V40_5_FULL_RUNNABLE_PROJECT.zip into a new folder.
3. Double-click RUN_THIS.bat.
4. Configure the Production key through the hidden prompt when requested.
5. Use the exact URL opened by the launcher.

The launcher and /api/health identify the installed release as V40.5 / 0.40.5.
Do not copy .env, .venv, .runtime or credentials from an older installation.
Keep the old installation and its history. See docs\MIGRATION_V40_5.md.

FIRST LIVE CHECK
Use RLSE0012710 and reconcile the generated draft against Joann's posted
October 10 timeline. The known RTST source-mapping and database-reference
differences still require separate validation before execution use.

PRODUCTION DIAGNOSTIC
DIAGNOSE_RLSE_V40_5.bat RLSE0012710
