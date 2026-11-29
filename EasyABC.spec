# PyInstaller spec for building EasyABC.app on macOS.  Build with ./build_macos.sh
import glob
import os
import subprocess

VERSION = '1.3.8.7'
HELPERS = ['abcm2ps', 'abc2midi', 'abc2abc', 'midi2abc']

brew_bin = os.path.join(subprocess.check_output(['brew', '--prefix'], text=True).strip(), 'bin')
binaries = [(os.path.realpath(os.path.join(brew_bin, h)), 'bin') for h in HELPERS]

datas = [
    ('img', 'img'),
    ('sound', 'sound'),
    ('locale', 'locale'),
    ('docs', 'docs'),
    ('reference.txt', '.'),
    ('gpl-license.txt', '.'),
]

# Local modules, some of which easy_abc.py imports lazily or via try/except
local_modules = [os.path.splitext(os.path.basename(p))[0] for p in glob.glob('*.py')
                 if os.path.basename(p) not in ('setup.py', 'main.py', 'easy_abc.py')]
hiddenimports = local_modules + ['pygame', 'pygame.midi', 'midi']

a = Analysis(
    ['easy_abc.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=['tkinter', 'win32api', 'win32process', 'winreg', '_winreg'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='EasyABC',
    console=False,
    argv_emulation=False,
    target_arch='arm64',
)

coll = COLLECT(exe, a.binaries, a.datas, name='EasyABC')

app = BUNDLE(
    coll,
    name='EasyABC.app',
    icon='img/EasyABC.icns',
    bundle_identifier='net.sourceforge.easyabc',
    version=VERSION,
    info_plist={
        'CFBundleShortVersionString': VERSION,
        'CFBundleVersion': VERSION,
        'NSHighResolutionCapable': True,
        'CFBundleDocumentTypes': [{
            'CFBundleTypeExtensions': ['abc'],
            'CFBundleTypeName': 'ABC notation file',
            'CFBundleTypeRole': 'Editor',
        }],
    },
)
