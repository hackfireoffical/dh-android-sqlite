import io, json, os, re, shutil, subprocess as sp, urllib.parse, urllib.request, zipfile, glob

MC, DH = '26.4', '3.5.0'
UA = {'User-Agent': 'hackfireoffical/dh-android-sqlite'}
def get(u): return urllib.request.urlopen(urllib.request.Request(u, headers=UA)).read()
def run(*a, **k):
    r = sp.run(a, text=True, capture_output=True, **k)
    if r.returncode: raise SystemExit('%s failed:\n%s' % (a[0], r.stderr[-4000:]))
    return r.stdout
def note(m): print('::notice::' + m, flush=True)

q = urllib.parse.urlencode({'loaders': '["fabric"]', 'game_versions': '["%s"]' % MC})
vers = json.loads(get('https://api.modrinth.com/v2/project/distanthorizons/version?' + q))
ver = next(v for v in vers if DH in v['version_number'])
note('DH ' + ver['version_number'])
jar = get(next(f for f in ver['files'] if f['primary'])['url'])

os.makedirs('dh')
pom = []
def scan(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    for n in z.namelist():
        if n.endswith('.jar'): scan(z.read(n))
        elif 'dh_sqlite/' in n and n.endswith('.class'):
            p = 'dh/' + n[n.index('dh_sqlite/'):]
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, 'wb').write(z.read(n))
        elif n.endswith('sqlite-jdbc/pom.properties'):
            pom.extend(re.findall(r'version=(\S+)', z.read(n).decode()))
        elif n.startswith('dhcomgithubluben/') and n.endswith('.class'):
            os.makedirs(os.path.dirname('zs/' + n), exist_ok=True)
            open('zs/' + n, 'wb').write(z.read(n))
scan(jar)

def natives(text): return set(re.findall(r'\bnative\b[^(;=]*?\b(\w+)\s*\(', text))
want = natives(run('javap', '-p', '-cp', 'dh', 'dh_sqlite.core.NativeDB'))
assert want, 'no native methods found'

run('git', 'clone', '-q', 'https://github.com/xerial/sqlite-jdbc', 'sj')
os.chdir('sj')
tags = [t for t in run('git', 'tag').split() if re.fullmatch(r'3\.\d+\.\d+\.\d+', t)]
tags.sort(key=lambda t: tuple(map(int, t.split('.'))), reverse=True)
def matches(t):
    return natives(run('git', 'show', t + ':src/main/java/org/sqlite/core/NativeDB.java')) == want
tag = pom[0] if pom and pom[0] in tags else next(t for t in tags if matches(t))
note('sqlite-jdbc ' + tag)
run('git', 'checkout', '-q', tag)

os.makedirs('out', exist_ok=True)
run('javac', '-d', 'out/cls', '-h', 'out', '-sourcepath', 'src/main/java', '-cp', os.environ['SLF4J'], 'src/main/java/org/sqlite/core/NativeDB.java')
def relocate(s):
    return (s.replace('Java_org_sqlite', 'Java_dh_1sqlite').replace('Lorg_sqlite', 'Ldh_1sqlite')
             .replace('org/sqlite', 'dh_sqlite'))
open('out/NativeDB.h', 'w').write(relocate(open('out/org_sqlite_core_NativeDB.h').read()))
open('out/NativeDB.c', 'w').write(relocate(open('src/main/java/org/sqlite/core/NativeDB.c').read()))

amal = 'sqlite-amalgamation-%d%02d%02d00' % tuple(map(int, tag.split('.')[:3]))
for y in ('2026', '2025', '2024'):
    try:
        zipfile.ZipFile(io.BytesIO(get('https://www.sqlite.org/%s/%s.zip' % (y, amal)))).extractall('out'); break
    except urllib.error.HTTPError: pass
src = 'out/' + amal
ext = open(src + '/sqlite3ext.h').read().replace('sqlite3_api;', 'sqlite3_api = 0;')
open('out/sqlite3ext.h', 'w').write(ext)
shutil.copy(src + '/sqlite3.h', 'out/sqlite3.h')
c = open(src + '/sqlite3.c').read()
c = re.sub(r'(?m)^opendb_out:', '  if(!db->mallocFailed && rc==SQLITE_OK){ rc = RegisterExtensionFunctions(db); }\nopendb_out:', c)
c += ''.join(open(f).read() for f in sorted(glob.glob('src/main/ext/*.c')))
open('out/sqlite3.c', 'w').write(c)

ndk = os.environ['ANDROID_NDK_LATEST_HOME'] + '/toolchains/llvm/prebuilt/linux-x86_64/bin/'
jh = os.environ['JAVA_HOME']
flags = ['-DSQLITE_' + f for f in '''ENABLE_LOAD_EXTENSION=1 ENABLE_COLUMN_METADATA CORE ENABLE_FTS3 ENABLE_FTS3_PARENTHESIS
ENABLE_FTS5 ENABLE_RTREE ENABLE_PERCENTILE ENABLE_STAT4 ENABLE_DBSTAT_VTAB ENABLE_MATH_FUNCTIONS THREADSAFE=1 DEFAULT_MEMSTATUS=0
DEFAULT_FILE_PERMISSIONS=0666 MAX_VARIABLE_NUMBER=250000 MAX_MMAP_SIZE=1099511627776 MAX_LENGTH=2147483647 MAX_COLUMN=32767
MAX_SQL_LENGTH=1073741824 MAX_FUNCTION_ARG=127 MAX_ATTACHED=125 MAX_PAGE_COUNT=4294967294 DISABLE_PAGECACHE_OVERFLOW_STATS
ENABLE_UPDATE_DELETE_LIMIT'''.split()] + ['-DHAVE_USLEEP=1']
so = 'out/libsqlitejdbc.so'
run(ndk + 'aarch64-linux-android26-clang', '-shared', '-fPIC', '-O2', '-Iout', '-I' + jh + '/include', '-I' + jh + '/include/linux',
    *flags, 'out/NativeDB.c', 'out/sqlite3.c', '-o', so, '-lm', '-ldl', '-llog', '-Wl,-z,max-page-size=16384')
run(ndk + 'llvm-strip', so)

syms = run(ndk + 'llvm-nm', '-D', '--defined-only', so)
missing = [m for m in want if 'Java_dh_1sqlite_core_NativeDB_' + m.replace('_', '_1') not in syms]
assert not missing, 'missing symbols: %s' % missing
note('all %d native methods exported' % len(want))

os.chdir('..')
run('git', 'clone', '-q', '--depth', '1', '--branch', 'v1.6.0-1', 'https://github.com/luben/zstd-jni', 'zj')
os.makedirs('zout')
srcs = []
for f in glob.glob('zj/src/main/native/**/*.[ch]', recursive=True):
    t = open(f, errors='surrogateescape').read()
    t = t.replace('Java_com_github_luben', 'Java_dhcomgithubluben').replace('com/github/luben', 'dhcomgithubluben')
    open(f, 'w', errors='surrogateescape').write(t)
    if f.endswith('.c'): srcs.append(f)
N = 'zj/src/main/native'
zso = 'zout/libzstd.so'
run(ndk + 'aarch64-linux-android26-clang', '-shared', '-fPIC', '-O3', '-DZSTD_LEGACY_SUPPORT=4', '-DZSTD_MULTITHREAD', '-DZSTD_DISABLE_ASM',
    '-I' + N, '-I' + N + '/common', '-I' + jh + '/include', '-I' + jh + '/include/linux', *srcs, '-o', zso, '-llog', '-Wl,-z,max-page-size=16384')
run(ndk + 'llvm-strip', zso)
zsyms = run(ndk + 'llvm-nm', '-D', '--defined-only', zso)
zmissing = []
for f in glob.glob('zs/**/*.class', recursive=True):
    cls = f[3:-6]
    for m in natives(run('javap', '-p', f)):
        sym = 'Java_%s_%s' % (cls.replace('_', '_1').replace('/', '_').replace('$', '_00024'), m.replace('_', '_1'))
        if sym not in zsyms: zmissing.append(sym)
note('zstd missing symbols: %s' % zmissing)

os.makedirs('src/dhfix')
open('src/dhfix/Fix.java', 'w').write('''package dhfix;
import java.nio.file.*;
public class Fix {
    public static void preLaunch() {
        try (var in = Fix.class.getResourceAsStream("/dhfix/libzstd.so")) {
            Path p = Files.createTempFile("dhfix-zstd", ".so");
            p.toFile().deleteOnExit();
            Files.copy(in, p, StandardCopyOption.REPLACE_EXISTING);
            System.setProperty("ZstdNativePath", p.toString());
        } catch (Exception e) { throw new RuntimeException(e); }
    }
}
''')
run('javac', '--release', '21', '-d', 'cls', 'src/dhfix/Fix.java')
meta = {'schemaVersion': 1, 'id': 'dh_android_sqlite', 'version': '1.0.0+dh' + DH, 'name': 'DH Android SQLite',
        'environment': '*', 'license': 'Apache-2.0', 'entrypoints': {'preLaunch': ['dhfix.Fix::preLaunch']},
        'depends': {'distanthorizons': '*'}}
with zipfile.ZipFile('dh-android-sqlite.jar', 'w', zipfile.ZIP_DEFLATED) as z:
    z.writestr('fabric.mod.json', json.dumps(meta))
    z.write('sj/' + so, 'dh_sqlite/native/Linux-Android/aarch64/libsqlitejdbc.so')
    z.write(zso, 'dhfix/libzstd.so')
    z.write('cls/dhfix/Fix.class', 'dhfix/Fix.class')
