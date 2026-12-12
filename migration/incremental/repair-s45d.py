#!/usr/bin/env python3
"""S45d: correct page ownership and exiting-worker lookup on exact S45c."""
import hashlib
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
def blob(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()

plan = [
    ("security/pfe/pfk.c", "c49b30e66f462a59b1fc3fa82e7d5cd142796dec", [
        ("#include <linux/bio.h>\n", "#include <linux/bio.h>\n#include <linux/mm.h>\n"),
        ("static struct inode *pfk_bio_get_inode(const struct bio *bio)\n{\n\tstruct inode *inode;",
         "static struct inode *pfk_bio_get_inode(const struct bio *bio)\n{\n\tstruct inode *inode;\n\tstruct page *page;\n\tstruct address_space *mapping;"),
        ("\tif (!bio->bi_io_vec->bv_page->mapping)\n\t\treturn NULL;\n\n\tif (!bio->bi_io_vec->bv_page->mapping->host)\n\t\treturn NULL;\n\n\treturn bio->bi_io_vec->bv_page->mapping->host;",
         "\t/*\n\t * The first BIO page can be a slab buffer or a compound tail.\n\t * Only a genuine file mapping supplies a PFE inode. Keep the\n\t * original first-vector convention for start/end/merge symmetry.\n\t */\n\tpage = compound_head(bio->bi_io_vec->bv_page);\n\tif (PageSlab(page) || PageSwapCache(page))\n\t\treturn NULL;\n\n\t/* Like page_mapping(), reject non-file mappings; unlike the\n\t * generic helper, never substitute swap or untag movable data.\n\t * Take one snapshot so the checked pointer is the one used.\n\t */\n\tmapping = READ_ONCE(page->mapping);\n\tif (!mapping || ((unsigned long)mapping & PAGE_MAPPING_FLAGS))\n\t\treturn NULL;\n\n\treturn READ_ONCE(mapping->host);")
    ]),
    ("kernel/sched/psi.c", "72f9b8ab233301f7e9df35f8db100b92c535f8be", [
        ("\t\t     (task->flags & PF_WQ_WORKER) &&\n\t\t     wq_worker_last_func(task) == psi_avgs_work))",
         "\t\t     (task->flags & PF_WQ_WORKER) &&\n\t\t     !(task->flags & PF_EXITING) &&\n\t\t     wq_worker_last_func(task) == psi_avgs_work))"),
        (" * itself going to sleep, or we'll ping-pong forever.",
         " * itself going to sleep, or we'll ping-pong forever.\n\t * On this older kthread implementation, exit can clear vfork_done\n\t * before the final scheduler dequeue. Do not query a dying worker.")
    ])
]
updates = {}
for name, expected, edits in plan:
    p = root / name
    data = p.read_bytes()
    if blob(data) != expected:
        raise RuntimeError((name, "unexpected input blob", blob(data)))
    for before, after in edits:
        before, after = before.encode(), after.encode()
        if data.count(before) != 1:
            raise RuntimeError((name, "edit anchor not unique", before))
        data = data.replace(before, after)
    updates[p] = data
for p, data in updates.items():
    p.write_bytes(data)
    print(p.relative_to(root), blob(data))
