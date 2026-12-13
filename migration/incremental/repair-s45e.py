#!/usr/bin/env python3
"""S45e: preserve original PFK behavior for non-file compound tail BIOs."""
import hashlib
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
def blob(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()

expected = {
    "security/pfe/pfk.c": "c49b30e66f462a59b1fc3fa82e7d5cd142796dec",
    "kernel/sched/psi.c": "72f9b8ab233301f7e9df35f8db100b92c535f8be",
    "mm/page_alloc.c": "e92932010978529c441186aa1d8b21162b64e798",
    "include/linux/mm_types.h": "db18d80beef5846738e1b8ebbe389a5c59fa0e49",
    "include/linux/poison.h": "51334edec506815a70868dd451d5c72944ed0a59",
}
for name, sha in expected.items():
    actual = blob((root / name).read_bytes())
    if actual != sha:
        raise RuntimeError((name, sha, actual))

p = root / "security/pfe/pfk.c"
data = p.read_bytes()
edits = [
    ("#include <linux/bio.h>\n", "#include <linux/bio.h>\n#include <linux/mm.h>\n"),
    ("static struct inode *pfk_bio_get_inode(const struct bio *bio)\n{\n\tstruct inode *inode;",
     "static struct inode *pfk_bio_get_inode(const struct bio *bio)\n{\n\tstruct inode *inode;\n\tstruct page *page, *head;"),
    ("\tif (!bio->bi_io_vec->bv_page->mapping)\n\t\treturn NULL;",
     "\t/* Linux 4.5 overlays tail mapping with compound metadata.\n"
     "\t * Non-file kernel buffers have no PFE inode, as in 4.4.\n"
     "\t * Preserve the DIO lookup and all other legacy PFK paths.\n"
     "\t */\n"
     "\tpage = bio->bi_io_vec->bv_page;\n"
     "\tif (PageTail(page)) {\n"
     "\t\thead = compound_head(page);\n"
     "\t\tif (PageSlab(head) || !READ_ONCE(head->mapping)) {\n"
     "\t\t\tpr_info_once(\"S45e PFK: non-file tail index=%ld slab=%d mapping=%016lx\\n\",\n"
     "\t\t\t\t     (long)(page - head), !!PageSlab(head),\n"
     "\t\t\t\t     (unsigned long)READ_ONCE(page->mapping));\n"
     "\t\t\treturn NULL;\n"
     "\t\t}\n"
     "\t}\n\n"
     "\tif (!bio->bi_io_vec->bv_page->mapping)\n\t\treturn NULL;")
]
for before, after in edits:
    before, after = before.encode(), after.encode()
    if data.count(before) != 1:
        raise RuntimeError(("edit anchor not unique", before))
    data = data.replace(before, after)
p.write_bytes(data)
print(p.relative_to(root), blob(data))
print("PSI unchanged; only non-file compound tails are handled differently.")
