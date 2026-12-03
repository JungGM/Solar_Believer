"""Build an isolated OpenCL LightGBM runtime using official release/MSYS2 inputs.

Does not replace the running CPU environment or change system drivers. Package
archives are SHA256 checked against the HTTPS repository metadata. Extraction
stays inside artifacts/amd_gpu. Use base Python after installing cmake and
zstandard into artifacts/amd_gpu/build_packages.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request


ROOT = Path("artifacts/amd_gpu").resolve()
PACKAGES = ROOT/"build_packages"
sys.path.insert(0, str(PACKAGES))
import zstandard  # noqa: E402


def download(url, path, sha256=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or (sha256 and hashlib.sha256(path.read_bytes()).hexdigest() != sha256):
        temporary = path.with_suffix(path.suffix+".partial")
        urllib.request.urlretrieve(url, temporary)
        if sha256 and hashlib.sha256(temporary.read_bytes()).hexdigest() != sha256:
            raise ValueError("Download checksum mismatch: "+path.name)
        temporary.replace(path)
    return path


def toolchain():
    database = ROOT/"ucrt64.db"
    download("https://repo.msys2.org/mingw/ucrt64/ucrt64.db", database)
    data = zstandard.ZstdDecompressor().decompress(database.read_bytes(), max_output_size=100_000_000)
    records, provides = {}, {}
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive:
            if not member.name.endswith("/desc"):
                continue
            text = archive.extractfile(member).read().decode()
            fields = {part.split("\n")[0].strip("%"):part.split("\n")[1:]
                for part in text.split("\n\n") if part.startswith("%")}
            records[fields["NAME"][0]] = fields
            for alias in fields.get("PROVIDES", []):
                provides[re.split(r"[<>=]", alias)[0]] = fields["NAME"][0]
    prefix = "mingw-w64-ucrt-x86_64-"
    pending = [prefix+name for name in ("gcc", "gcc-libs", "boost", "opencl-headers", "opencl-icd", "ninja")]
    chosen = {}
    while pending:
        name = re.split(r"[<>=]", pending.pop())[0]
        name = name if name in records else provides.get(name, name)
        if name in chosen:
            continue
        if name not in records:
            raise ValueError("Unresolved portable toolchain dependency: "+name)
        chosen[name] = records[name]
        pending.extend(records[name].get("DEPENDS", []))
    receipts = []
    for name, record in sorted(chosen.items()):
        filename = record["FILENAME"][0]
        expected = record["SHA256SUM"][0]
        path = ROOT/"downloads"/filename
        print(json.dumps(dict(stage="package", name=name, compressed_bytes=int(record["CSIZE"][0]))), flush=True)
        download("https://repo.msys2.org/mingw/ucrt64/"+filename, path, expected)
        receipt = ROOT/"installed"/(name+".json")
        if not receipt.exists() or json.loads(receipt.read_text())["sha256"] != expected:
            with path.open("rb") as stream, zstandard.ZstdDecompressor().stream_reader(stream) as reader:
                with tarfile.open(fileobj=reader, mode="r|") as archive:
                    for member in archive:
                        if member.name.startswith("ucrt64/"):
                            archive.extract(member, ROOT/"toolchain", filter="data")
            receipt.parent.mkdir(exist_ok=True)
            receipt.write_text(json.dumps(dict(name=name, filename=filename, sha256=expected)))
        receipts.append(dict(name=name, filename=filename, sha256=expected))
    return ROOT/"toolchain/ucrt64", receipts


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    prefix, receipts = toolchain()
    headers = {"User-Agent":"Solar-model-training"}
    release = json.load(urllib.request.urlopen(urllib.request.Request(
        "https://api.github.com/repos/lightgbm-org/LightGBM/releases/tags/v4.7.0", headers=headers), timeout=30))
    asset = next(a for a in release["assets"] if a["name"] == "LightGBM-complete_source_code_tar_gz.tar.gz")
    expected = asset.get("digest")
    expected = expected.split(":", 1)[1] if expected and expected.startswith("sha256:") else None
    archive = download(asset["browser_download_url"], ROOT/"downloads"/asset["name"], expected)
    source_root = ROOT/"source"
    if not source_root.exists():
        source_root.mkdir()
        with tarfile.open(archive, "r:gz") as stream:
            stream.extractall(source_root, filter="data")
    source = next(p.parent for p in source_root.rglob("CMakeLists.txt")
        if (p.parent/"python-package").exists() and (p.parent/"src/treelearner").exists())
    # Bundled Boost.Compute predates the Boost >=1.86 SHA1 digest API.
    # This changes its kernel-cache key formatting, never the training loss.
    # Upstream issue: https://github.com/boostorg/compute/issues/889
    sha_header = source/"external_libs/compute/include/boost/compute/detail/sha1.hpp"
    old = """            unsigned int digest[5];
            h.get_digest(digest);

            std::ostringstream buf;
            for(int i = 0; i < 5; ++i)
                buf << std::hex << std::setfill('0') << std::setw(8) << digest[i];"""
    new = """            boost::uuids::detail::sha1::digest_type digest;
            h.get_digest(digest);

            std::ostringstream buf;
#if BOOST_VERSION >= 108600
            for(int i = 0; i < 20; ++i)
                buf << std::hex << std::setfill('0') << std::setw(2) << static_cast<unsigned int>(digest[i]);
#else
            for(int i = 0; i < 5; ++i)
                buf << std::hex << std::setfill('0') << std::setw(8) << digest[i];
#endif"""
    header = sha_header.read_text()
    if old in header:
        sha_header.write_text(header.replace(old, new))
    cmake = PACKAGES/"cmake/data/bin/cmake.exe"
    env = dict(os.environ, PATH=str(prefix/"bin")+os.pathsep+os.environ["PATH"])
    build = ROOT/"build"
    command = [str(cmake), "-S", str(source), "-B", str(build), "-G", "Ninja",
        "-DUSE_GPU=ON", "-DBUILD_CLI=OFF", "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_C_COMPILER="+str(prefix/"bin/gcc.exe"),
        "-DCMAKE_CXX_COMPILER="+str(prefix/"bin/g++.exe"),
        "-DCMAKE_MAKE_PROGRAM="+str(prefix/"bin/ninja.exe"),
        "-DCMAKE_PREFIX_PATH="+str(prefix), "-DBOOST_ROOT="+str(prefix),
        "-DBoost_USE_STATIC_LIBS=ON", "-DOpenCL_INCLUDE_DIR="+str(prefix/"include"),
        "-DOpenCL_LIBRARY="+str(prefix/"lib/libOpenCL.dll.a")]
    print(json.dumps(dict(stage="configure", source=str(source))), flush=True)
    subprocess.run(command, env=env, check=True)
    subprocess.run([str(cmake), "--build", str(build), "--parallel", "2"], env=env, check=True)
    candidates = [p for base in (build, source) for p in base.rglob("*lightgbm*.dll")]
    if not candidates:
        raise RuntimeError("Compiled GPU library is missing")
    library = max(candidates, key=lambda p:p.stat().st_mtime)
    data = library.read_bytes()
    if b"This is the GPU trainer" not in data:
        raise RuntimeError("Compiled library does not include OpenCL training")
    original = Path(".venv/Lib/site-packages/lightgbm").resolve()
    runtime = ROOT/"runtime/lightgbm"
    shutil.copytree(original, runtime, dirs_exist_ok=True)
    target = runtime/"bin/lib_lightgbm.dll"
    shutil.copy2(library, target)
    manifest = dict(version="4.7.0", backend="OpenCL", device_platform=0, device_id=0,
        target_device="AMD gfx1012 / Radeon RX 5500", library=str(target),
        library_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
        source_url=asset["browser_download_url"], source_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
        boost_compute_sha1_compatibility_patch="https://github.com/boostorg/compute/issues/889",
        patched_header_sha256=hashlib.sha256(sha_header.read_bytes()).hexdigest(),
        toolchain_packages=receipts, original_cpu_environment_unchanged=True)
    (ROOT/"build_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    print(json.dumps(dict(stage="built", library=str(target), sha256=manifest["library_sha256"])), flush=True)


if __name__ == "__main__":
    main()
