#!/usr/bin/env bash
# Compare user-uploaded full boot partition payload hashes to immutable build evidence.
# No rebuild, checkout, flashing, or source mutations.
set -Eeuo pipefail
trap 'rc=$?; printf "ERROR line %s (%s): %s\n" "$LINENO" "$rc" "$BASH_COMMAND" >&2; exit "$rc"' ERR
report="$(realpath "$1")"
ram="$(dirname "$ARTIFACT_ROOT")/incremental-cache"
repo="$HOME/.cache/kernel_samsung_gts4l/incremental-upstream/reconciled-releases.git"
exec 9>"$ram/merge.lock"
flock 9
test "$(git -C "$repo" rev-parse refs/heads/integrated/v4.5-s45c)" = b9a4ae8ac6786353c41c9dc7a94e6e881274eb9b
test "$(git -C "$repo" rev-parse refs/heads/integrated/v4.5-s45d-49029316233-1)" = 239c7714ec338d4293f6c5e1bbd6f5dc47c8b393
test "$(git -C "$repo" rev-parse refs/heads/integrated/v4.5-s45e-49045641494-1)" = c83f6824f5c27b85a73d39c786700d9946a69578
python3 - "$report" "$ram" "$ARTIFACT_ROOT" <<'PY'
import hashlib, pathlib, re, sys, zlib
report, ram, artifacts=map(pathlib.Path,sys.argv[1:])
H=lambda b:hashlib.sha256(b).hexdigest()
cases=[
 ("S45c","stability-v45","49022771783","cf1e3fbdcaf0ac8e3b5b7567d360572781ab247ccea0b33c49f7478cb860f23b","f76658b895d2896141ffeeb261476689f1fe6d47062de6a468aea1efe0c1aca4","35b982c9e265498443a7c296ef89813d3c97cf22278cfcf58807970fab080e2b","6bb825285cfe3c81d81290d5117d9b457d0613bb2c048175d0330edcc144452c"),
 ("S45d_D45b","stability-v45-s45d","49029316233","0c2b296b2fb0448e0ba5133a43a10b9fc5bf4294838dc1a0897efe28bf9e8e58","0be1fd511dcc8491569f311dfb95d374b4a7ac7d2e9626e97f4108743024d236","d386a2dc5db50e6b4e85c7265a8cc7fd2353aef06f86ee9a75eeb0d347a86550","2ff10d678f66530edf4ff6167e321f3b5eb5e9939c070883a0173853a49d2d37"),
 ("S45e","stability-v45-s45e","49045641494","dd485e9aded41aee56cc18e4ad416abe5782b52fd51353f3d9c9021964696da0","2d8318491ba5adb81634b17d23c6dab77b152ab2f14178a6eb0f4209b234f962","f5c63f9e198b87e3e87895019d5344e7f9247fbe835a2c2075a5111daf90981f","6bb825285cfe3c81d81290d5117d9b457d0613bb2c048175d0330edcc144452c"),
]
def parse_config(data):
    out={}
    for line in data.decode(errors="replace").splitlines():
        if line.startswith("CONFIG_") and "=" in line:
            k,v=line.split("=",1);out[k]=v
        elif line.startswith("# CONFIG_") and line.endswith(" is not set"):
            out[line[2:-11]]="n"
    return out
rows=["case\tbuild_gzip_verified\tflashed_gzip_match\tflashed_raw_match\tflashed_dtb_match\tactual_config_matches_record\tembedded_config_matches_actual"]
for label,work,run,gz_expected,raw_device,gz_device,dtb_device in cases:
    print("\n=== "+label+" ===",flush=True)
    out=ram/work/"out"
    prior=artifacts/f"incremental-{run}-1"/"summary"
    boot=out/"arch/arm64/boot"
    gz=boot/"Image.gz"
    if not gz.is_file() or not (boot/"Image.gz-dtb").is_file():
        print("Missing retained payloads: "+str(boot))
        rows.append(label+"\tunavailable\tunavailable\tunavailable\tunavailable\tunavailable\tunavailable")
        continue
    compressed=gz.read_bytes()
    digest=H(compressed)
    valid=digest==gz_expected
    print("build_gzip_sha256="+digest)
    print("build_gzip_verified="+str(int(valid)))
    if not valid:
        print("Retained build gzip differs from recorded hash; refusing to identify this output as the prior build.")
        rows.append(label+"\t0\tunavailable\tunavailable\tunavailable\tunavailable\tunavailable")
        continue
    d=zlib.decompressobj(31)
    raw=d.decompress(compressed)+d.flush()
    if not d.eof or d.unused_data:
        raise RuntimeError("Unexpected extra bytes in bare gzip for "+label)
    combined=(boot/"Image.gz-dtb").read_bytes()
    if not combined.startswith(compressed):
        raise RuntimeError("Combined payload prefix mismatch for "+label)
    tail=combined[len(compressed):]
    rd=H(raw);td=H(tail)
    print("build_raw_sha256="+rd)
    print("device_raw_sha256="+raw_device)
    print("build_dtb_sha256="+td)
    print("device_dtb_sha256="+dtb_device)
    rawmatch=rd==raw_device
    gzmatch=digest==gz_device
    dtbmatch=td==dtb_device
    print("flashed_raw_match="+str(int(rawmatch)))
    print("flashed_gzip_match="+str(int(gzmatch)))
    print("flashed_dtb_match="+str(int(dtbmatch)))
    # D45b deliberately used original 4.4 DTB; a mismatch is expected there.
    # Block hashes permit direct comparison to local uploaded images without moving user data.
    (report/f"{label}-raw-blocks.tsv").write_text("offset\tbytes\tsha256\n"+"".join(f"{i}\t{len(raw[i:i+4096])}\t{H(raw[i:i+4096])}\n" for i in range(0,len(raw),4096)))
    start=raw.find(b"IKCFG_ST");end=raw.find(b"IKCFG_ED",start+8)
    actual=out/".config"; recorded=prior/"kernel.config"
    configmatch="unavailable";embeddedmatch="unavailable"
    if actual.is_file() and recorded.is_file():
        data=actual.read_bytes();rec=recorded.read_bytes()
        configmatch=str(int(data==rec))
        (report/f"{label}-actual.config").write_bytes(data)
        if start>=0 and end>start:
            embedded=zlib.decompress(raw[start+8:end],31)
            (report/f"{label}-embedded.config").write_bytes(embedded)
            embeddedmatch=str(int(parse_config(data)==parse_config(embedded)))
        cfg=parse_config(data)
        for key in ("CONFIG_PSTORE","CONFIG_PSTORE_RAM","CONFIG_PSTORE_CONSOLE","CONFIG_SEC_DEBUG","CONFIG_SEC_DEBUG_RESET_REASON","CONFIG_ANDROID_BINDERFS","CONFIG_IKCONFIG","CONFIG_IKCONFIG_PROC","CONFIG_RANDOMIZE_BASE","CONFIG_RELOCATABLE","CONFIG_PANIC_ON_OOPS","CONFIG_PANIC_TIMEOUT"):
            print(key+"="+cfg.get(key,"absent"))
    print("actual_config_matches_record="+configmatch)
    print("embedded_config_matches_actual="+embeddedmatch)
    rows.append("\t".join((label,"1",str(int(gzmatch)),str(int(rawmatch)),str(int(dtbmatch)),configmatch,embeddedmatch)))
(report/"comparison.tsv").write_text("\n".join(rows)+"\n")
print("\n"+"\n".join(rows))
PY
for ref in integrated/v4.5-s45c integrated/v4.5-s45d-49029316233-1 integrated/v4.5-s45e-49045641494-1; do
    printf '\n--- %s kernel/Makefile ---\n' "$ref"
    git -C "$repo" show "$ref:kernel/Makefile" | grep -A2 -B2 'config_data.gz:'
done
printf 'audit_complete=1\nsource_modified=0\nkernel_rebuilt=0\n' | tee "$report/result.txt"
