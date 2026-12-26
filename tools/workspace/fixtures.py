"""Inspect distributable task and answer fixtures without extracting nested archives."""
import bz2
import gzip
import hashlib
import io
import lzma
import tarfile
import zipfile
import zlib

from . import package
from .package import need
from .release_archive import RUN

_HEADER_ONLY=bytes.fromhex('1f8b08000000000000ff')
MEMBER_LIMIT=64*1024**2
EXPANDED_LIMIT=512*1024**2
COUNT_LIMIT=50000


# Reviewed generated language labels, not a path or prefix exemption. The
# module sum matches go.sum. The member matches the upstream Git blob
# be0fcdc0b1407f458aa3ffebf382afb5045e7b58 in golang/text at
# 724af9c35838492dcaacc1ac51a8a0187c994c54 (v0.40.0), see #404.
# Pin both immutable byte streams and all three reviewed marker spans.
_DISPLAY_RECORD=(
    'golang.org/x/text@v0.40.0/language/display/tables.go',
    '07757384728d0f52dd85c1f3f163405e6396b2b0fb7eb7d6b610f2a711d69ee3',
    '427ea424d7252af0e6dd43453828c4bcf30cb1a90049f9f09354f6e93d27e036',
    ((409810,57),(1709151,43),(1711090,38)))


def _reviewed_display_table(data,member):
    """Recognize the reviewed language label collisions in exactly one public Go module."""
    if member is None:
        return False
    parent,name=member
    path,archive,digest,locations=_DISPLAY_RECORD
    if (name!=path or hashlib.sha256(data).hexdigest()!=digest or
            hashlib.sha256(parent).hexdigest()!=archive):
        return False
    hits=tuple((m.start(),m.end()-m.start()) for m in package.BANNED.finditer(data))
    return (hits==locations and all(data[i:i+3]==b'sk-' for i,_ in hits) and
            not package.storage_material(data) and not package.relay_material(data) and
            not package.resolver_material(data))


# Release provenance for two immutable public dependencies. Only these members
# have been reviewed. Their whole parent archive must match as well. The wheel
# contains a concatenated CSS string table ("mask-" matched at its third byte).
# The Go module ships static test fixtures, including example key blocks.
# https://pypi.org/pypi/nh3/0.3.8/json
# https://github.com/golang/crypto (corresponding release tags)
# v0.17.0 h1:r8bRNjWL3GshPW3gkd+RpvzWrZAwPS49OmTGZ/uhM4k=
# v0.32.0 h1:euUpcYgM8WcP71gNpTqQCn6rC2t6ULUPiOzfWaXVVfc=
# v0.35.0 h1:b15kiHdrGCHrP6LvwaQ3c03kgNhhiMgvlhxHQhmg2Xs=
# v0.45.0 h1:jMBrvKuj23MTlT0bQEOBcAE0mjg8mK9RXFhRH6nyF3Q=
# v0.52.0 h1:RMs7fP2rXdep0CftQlK8Uf+kibLm7qkCcradZWYz988=
_GO_ZIPS = {
    'v0.17.0': '97ea91df712ac1ca39c122480489be532b437bf4aeb5d781465cb1cf39824083',
    'v0.32.0': '959d6b2fb5ee7d50113a0cb26dbdd8fa06710d4e97fae709be2d2755e827ede7',
    'v0.35.0': '9dc98c1a8de31f00a4d62e7f205275a2fb6263f59b2c14eac3abb88650a4e146',
    'v0.45.0': '416335b9102df16747b29fe58d034d6d9fb70af314740136fb0a37ae8c568705',
    'v0.52.0': 'a4dca44f467a3d8745aef41147c7bc6a90cdcfda9c42ae0585888bf046c7941e',
}
_PUBLIC_INPUTS = {
    'nh3/nh3.abi3.so': (
        '3e97326a8c7b537b5583aad483f249d7c8d0398fbf7b61a995fc508ffdc0d2ee',
        '46de167e268796b98618e609816000971c47b68d34b96915c23c181fe248a210', 1),
    'golang.org/x/crypto@v0.17.0/acme/jws_test.go': (
        _GO_ZIPS['v0.17.0'], '47c0664f2f893327ff92aa781842affceb9686f3e3f2d7f501f5c9c5e5d86a14', 4),
    'golang.org/x/crypto@v0.17.0/ssh/testdata/keys.go': (
        _GO_ZIPS['v0.17.0'], 'e8b48965b374cd424a2c1fa12c154ff720db086a97ad7da55abc0c43b8781070', 18),
    'golang.org/x/crypto@v0.32.0/acme/jws_test.go': (
        _GO_ZIPS['v0.32.0'], '47c0664f2f893327ff92aa781842affceb9686f3e3f2d7f501f5c9c5e5d86a14', 4),
    'golang.org/x/crypto@v0.32.0/ssh/test/session_test.go': (
        _GO_ZIPS['v0.32.0'], 'a1d015e0b175d751df243d2fec0ae12015f11e12c18b54861de1e173935fab43', 1),
    'golang.org/x/crypto@v0.32.0/ssh/testdata/keys.go': (
        _GO_ZIPS['v0.32.0'], '3627999957f1ed4667992b0029f5f8e775cd29fa975b01c2ecacee20a731dcb6', 18),
    'golang.org/x/crypto@v0.35.0/acme/jws_test.go': (
        _GO_ZIPS['v0.35.0'], '47c0664f2f893327ff92aa781842affceb9686f3e3f2d7f501f5c9c5e5d86a14', 4),
    'golang.org/x/crypto@v0.35.0/ssh/test/session_test.go': (
        _GO_ZIPS['v0.35.0'], 'a1d015e0b175d751df243d2fec0ae12015f11e12c18b54861de1e173935fab43', 1),
    'golang.org/x/crypto@v0.35.0/ssh/testdata/keys.go': (
        _GO_ZIPS['v0.35.0'], '3627999957f1ed4667992b0029f5f8e775cd29fa975b01c2ecacee20a731dcb6', 18),
    'golang.org/x/crypto@v0.45.0/acme/jws_test.go': (
        _GO_ZIPS['v0.45.0'], '47c0664f2f893327ff92aa781842affceb9686f3e3f2d7f501f5c9c5e5d86a14', 4),
    'golang.org/x/crypto@v0.45.0/ssh/test/session_test.go': (
        _GO_ZIPS['v0.45.0'], '1bf941c63519c4744e2c695966c103fbdd4309d1fe84b349fa0819891a3d1ac7', 1),
    'golang.org/x/crypto@v0.45.0/ssh/testdata/keys.go': (
        _GO_ZIPS['v0.45.0'], '2dad445a36ecf0aed83ac85061216073aee0cf9e93ad7bacf51162d9d69f23aa', 21),
    'golang.org/x/crypto@v0.52.0/acme/jws_test.go': (
        _GO_ZIPS['v0.52.0'], '47c0664f2f893327ff92aa781842affceb9686f3e3f2d7f501f5c9c5e5d86a14', 4),
    'golang.org/x/crypto@v0.52.0/ssh/test/session_test.go': (
        _GO_ZIPS['v0.52.0'], '1bf941c63519c4744e2c695966c103fbdd4309d1fe84b349fa0819891a3d1ac7', 1),
    'golang.org/x/crypto@v0.52.0/ssh/testdata/keys.go': (
        _GO_ZIPS['v0.52.0'], '2dad445a36ecf0aed83ac85061216073aee0cf9e93ad7bacf51162d9d69f23aa', 21),
}


def reviewed_public_input(data, member):
    if member is None:
        return False
    parent, name = member
    if name not in _PUBLIC_INPUTS:
        return False
    outer, inner, count = _PUBLIC_INPUTS[name]
    if (hashlib.sha256(data).hexdigest() != inner or
            hashlib.sha256(parent).hexdigest() != outer):
        return False
    hits = list(package.BANNED.finditer(data))
    if len(hits) != count:
        return False
    if outer in _GO_ZIPS.values():
        if not all(m.group().startswith(b'-----BEGIN ') for m in hits):
            return False
    elif (len(hits) != 1 or hits[0].span() != (581354, 581520)
          or data[581352:581357] != b'mask-'):
        return False
    return not package.private_material(package.BANNED.sub(b'', data))


# This exact workbook is generated by TestZip64 in file_test.go at
# qax-os/excelize 163c7cc0441a2c03d1602f7a1ea3050313567d70. The observed XML
# was independently checked: 131 rows x 1000 inline cells, each containing
# exactly 32767 copies of "c". Verified without extracting the workbook.
_ZIP64_PARENT = '9ee02f650f9b75769a4071bb3d21402130422308fc6c4ad1a6cec5d8de553092'
_ZIP64_SHEET = 'd0ca41fc65032f3e32bf38a10410928da43c4ba88b6895f71b7f98401783164f'
_ZIP64_BYTES = 4298568965


# TestStreamWriter in the same project writes generated data to test/.
# The additional worksheet was inspected in full, including its 51,191
# rows of 50 integers each. Randomized runs with other bytes have no match.
_VERIFIED_SHEETS = {
    (8551019, 8545231, _ZIP64_BYTES): (_ZIP64_PARENT, _ZIP64_SHEET),
    (16335546, 16330051, 80680165): (
        '097646a51bc4023b36ec0b875deaccfa09923c91a275f0e3dbf56d0fca9b5e3c',
        '5f51a9811914e4a03c10bcb7aeda15574b77f2a3212d48dd9f7bdadd341270ad',
    ),
}


def verified_zip64_sheet(parent, archive, info):
    """Stream only a pinned worksheet. All other entries use normal limits."""
    if info.filename != 'xl/worksheets/sheet1.xml' or info.flag_bits & 1:
        return False
    expected = _VERIFIED_SHEETS.get((len(parent), info.compress_size, info.file_size))
    if not expected or hashlib.sha256(parent).hexdigest() != expected[0]:
        return False
    size = 0
    digest = hashlib.sha256()
    with archive.open(info) as reader:
        while True:
            chunk = reader.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            need(size <= info.file_size, 'nested fixture inspection limit exceeded')
            digest.update(chunk)
    need(size == info.file_size and digest.hexdigest() == expected[1],
         'unverified worksheet')
    return True


def header_only_test_input(name,data):
    """Two deliberately incomplete archive headers with no payload bytes."""
    # The offline wheel audit exercise ships a damaged file. The local ZIP
    # header declares a 22-byte filename but stops ten bytes into that name.
    if len(data)==40 and name in (
            'pkg/environment/workspace/release-drop/batch-c/delta_ship-1.0-py3-none-any.whl',
            'files/0/release-drop/batch-c/delta_ship-1.0-py3-none-any.whl'):
        return hashlib.sha256(data).hexdigest()=='6bae51719d5d1027c4eec2a09f475203eeb69a93b324fd1f96252219630c0756'
    return data==_HEADER_ONLY and name in (
        'pkg/environment/workspace/tests/fixtures/malformed.tar.gz',
        'files/0/tests/fixtures/malformed.tar.gz')


def bzip2_payload(data, limit):
    """Read plain or concatenated bzip2 fixtures, rejecting uninspected tails.

    BZ2File can silently ignore non-stream data after a complete member.
    Feeding bounded chunks to the decompressor also avoids repeatedly copying
    the rest of the input when a fixture contains many small streams.
    """
    need(type(limit) is int and 0 <= limit <= MEMBER_LIMIT,
         'nested fixture inspection limit exceeded')
    result = bytearray()
    position = streams = 0
    while position < len(data):
        streams += 1
        need(streams <= COUNT_LIMIT, 'nested fixture inspection limit exceeded')
        need(data.startswith(b'BZh', position), 'incomplete nested bzip2 inspection')
        decoder = bz2.BZ2Decompressor()
        while not decoder.eof:
            need(position < len(data), 'incomplete nested bzip2 inspection')
            chunk = data[position:position + 65536]
            position += len(chunk)
            result.extend(decoder.decompress(chunk, max_length=limit + 1 - len(result)))
            need(len(result) <= limit, 'nested fixture inspection limit exceeded')
        position -= len(decoder.unused_data)
    need(streams, 'incomplete nested bzip2 inspection')
    return bytes(result)


class Inspection:
    def __init__(self):
        self.left=EXPANDED_LIMIT
        self.members=0
        self._inspected = {}

    def charge(self,size):
        self.members+=1
        self.left-=size
        need(self.members<=COUNT_LIMIT and 0<=size<=MEMBER_LIMIT and self.left>=0,
             'nested fixture inspection limit exceeded')

    def visit(self,data,depth=0,*,zip_member=None):
        need(not package.private_material(data) or _reviewed_display_table(data,zip_member)
             or reviewed_public_input(data,zip_member),
             'private data in release material')
        if not (data.startswith((b'PK\x03\x04',b'\x1f\x8b',b'BZh',b'\xfd7zXZ\x00'))
                or data[257:262]==b'ustar'):
            return
        need(depth<6,'nested fixture inspection limit exceeded')
        src=io.BytesIO(data)
        if data.startswith(b'PK\x03\x04'):
            with zipfile.ZipFile(src) as z:
                for m in z.infolist():
                    if (depth == 0 and m.file_size > MEMBER_LIMIT
                            and verified_zip64_sheet(data, z, m)):
                        self.charge(0)
                        continue
                    self.charge(m.file_size)
                    need(not m.flag_bits&1,'encrypted nested fixture')
                    if not m.is_dir():
                        self.visit(z.read(m),depth+1,zip_member=(data,m.filename))
        elif data.startswith((b'\x1f\x8b',b'BZh',b'\xfd7zXZ\x00')):
            limit=min(MEMBER_LIMIT,self.left)+1
            if data.startswith(b'\xfd7zXZ\x00'):
                decoder=lzma.LZMADecompressor(memlimit=128*1024**2)
                block=decoder.decompress(data,max_length=limit)
                need(decoder.eof and not decoder.unused_data,'incomplete nested xz inspection')
            elif data.startswith(b'BZh'):
                block = bzip2_payload(data, limit - 1)
            else:
                with gzip.GzipFile(fileobj=src) as f:
                    block=f.read(limit)
            self.charge(len(block))
            self.visit(block,depth+1)
        else:
            with tarfile.open(fileobj=src,mode='r:') as arc:
                for m in arc:
                    self.charge(m.size)
                    if m.isfile():
                        self.visit(arc.extractfile(m).read(),depth+1)

    def member(self,name,data):
        """Check one outer file. Nested members never inherit a fixture exception."""
        if header_only_test_input(name,data):
            need(not package.private_material(data),'private data in release material')
            return
        try:
            self.visit(data)
        except (ValueError,EOFError,OSError,tarfile.TarError,zipfile.BadZipFile,
                lzma.LZMAError,zlib.error,RuntimeError) as exc:
            # Do not echo decoder errors, which may contain data from the input.
            known=('private data in release material','nested fixture inspection limit exceeded',
                   'encrypted nested fixture','incomplete nested xz inspection')
            reason=str(exc) if isinstance(exc,ValueError) and str(exc) in known else 'unreadable nested fixture'
            label=repr(name[:240]) if not package.private_material(name.encode('utf-8','surrogateescape')) else '<redacted>'
            raise ValueError(f'{reason} in {label} ({type(exc).__name__})') from None

    def archive(self,path):
        # The outer archive shape and sizes were already verified by release.restore.
        # A submitted workspace frequently includes the unchanged dependency
        # archives from the starting tree. Reuse an inspection only for the same
        # path and bytes in the following answer. Each source match is used once.
        # The compressed inputs themselves are always read from the signed tar.
        previous, self._inspected = self._inspected, {}
        accepted = {}
        with tarfile.open(path,'r|*') as arc:
            for m in arc:
                if not m.isfile():
                    continue
                need(0 <= m.size < package.MAX, 'oversized release member')
                data = arc.extractfile(m).read()
                need(len(data) == m.size, 'truncated release member')
                if m.name.startswith('files/0/'):
                    key = m.name[len('files/0/'):]
                    if key in previous and previous.pop(key) == hashlib.sha256(data).digest():
                        continue
                before = self.members
                self.member(m.name, data)
                if self.members > before and m.name.startswith('pkg/environment/workspace/'):
                    key = m.name[len('pkg/environment/workspace/'):]
                    accepted[key] = hashlib.sha256(data).digest()
        self._inspected = accepted


def check(folder):
    """Check all public text, nested packages and submitted files. Image contents have a separate audit."""
    check=Inspection()
    for path in (folder/'task.tar',folder/RUN/'submission.tar.gz'):
        check.archive(path)
    for path in (folder/RUN/'session.jsonl',folder/RUN/'verify.json',folder/'README.md',
                 folder/'SHA256SUMS',folder/'task.json'):
        check.visit(path.read_bytes())
    return check.members
