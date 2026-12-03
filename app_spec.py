"""Afterglow's settings for sharedcore (the app's identity stays in the app's own modules)."""
from sharedcore.appspec import AppSpec

SPEC = AppSpec(
    app='Afterglow', slug='afterglow', prefix='AFTERGLOW', port=8510,
    install_folder='AfterglowApp', data_folder='Afterglow',
    icon=r'assets\afterglow_icon.ico', shortcut='Afterglow.lnk',
    # timezonefinder publishes no wheel for Windows: pip builds it from source. Without a C compiler the build
    # still succeeds and timezonefinder runs in pure Python (checked 2 Dec 2026, finding SA-30).
    no_binary=('timezonefinder',),
    data_dirs={'AFTERGLOW_TILE_CACHE': ('cache', 'tiles'), 'AFTERGLOW_DATA_CACHE': ('cache', 'data')},
    move_old=('cache',),
    clear_title='stored elevation tiles and downloaded sky data',
    clear_text=('Elevation tiles and downloaded sky data (such as comet orbits) are kept on this computer so that '
                'the next look at the same place is faster. The tiles also show which places have been looked up. '
                'Clear them before you lend or hand on this computer.'),
)
