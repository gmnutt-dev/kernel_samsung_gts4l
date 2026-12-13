#!/usr/bin/env python3
"""S45f: trace S45c without fixing PFK or PSI, restore truthful IKCONFIG."""
import hashlib
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
def blob(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()

for name,sha in {
    "security/pfe/pfk.c":"c49b30e66f462a59b1fc3fa82e7d5cd142796dec",
    "kernel/sched/psi.c":"72f9b8ab233301f7e9df35f8db100b92c535f8be",
    "mm/page_alloc.c":"e92932010978529c441186aa1d8b21162b64e798",
    "include/linux/mm_types.h":"db18d80beef5846738e1b8ebbe389a5c59fa0e49",
    "include/linux/poison.h":"51334edec506815a70868dd451d5c72944ed0a59",
}.items():
    assert blob((root/name).read_bytes())==sha, name

plans = {
    "kernel/Makefile": [
        ("$(obj)/config_data.gz: arch/arm64/configs/msmcortex-perf_expanded_defconfig FORCE",
         "$(obj)/config_data.gz: $(KCONFIG_CONFIG) FORCE")
    ],
    "init/main.c": [
        ('\tpr_notice("%s", linux_banner);\n', '\tpr_notice("%s", linux_banner);\n\tpr_notice("S45f: start_kernel\\n");\n'),
        ("\tsetup_arch(&command_line);\n", '\tsetup_arch(&command_line);\n\tpr_notice("S45f: setup_arch complete\\n");\n'),
        ("\tmm_init();\n", '\tmm_init();\n\tpr_notice("S45f: mm_init complete\\n");\n'),
        ("\tconsole_init();\n", '\tconsole_init();\n\tpr_notice("S45f: console_init complete\\n");\n'),
        ("\trest_init();\n", '\tpr_notice("S45f: entering rest_init\\n");\n\trest_init();\n'),
        ("\tsmp_init();\n\tsched_init_smp();", '\tsmp_init();\n\tsched_init_smp();\n\tpr_notice("S45f: SMP complete\\n");'),
        ("\tfor (fn = initcall_levels[level]; fn < initcall_levels[level+1]; fn++)\n\t\tdo_one_initcall(*fn);",
         '\tpr_notice("S45f: initcall level %s begin\\n", initcall_level_names[level]);\n'
         '\tfor (fn = initcall_levels[level]; fn < initcall_levels[level+1]; fn++)\n\t\tdo_one_initcall(*fn);\n'
         '\tpr_notice("S45f: initcall level %s complete\\n", initcall_level_names[level]);'),
        ("\tdo_basic_setup();\n", '\tpr_notice("S45f: entering do_basic_setup\\n");\n\tdo_basic_setup();\n\tpr_notice("S45f: do_basic_setup complete\\n");\n'),
    ],
    "security/pfe/pfk.c": [
        ("#include <linux/bio.h>\n", "#include <linux/bio.h>\n#include <linux/mm.h>\n"),
        ("static struct inode *pfk_bio_get_inode(const struct bio *bio)\n{\n\tstruct inode *inode;",
         "static struct inode *pfk_bio_get_inode(const struct bio *bio)\n{\n\tstruct inode *inode;\n\tstruct page *page;\n\tunsigned long raw_mapping;"),
        ("\tif (!bio->bi_io_vec->bv_page->mapping)\n\t\treturn NULL;",
         "\t/* Diagnostic snapshots only: preserve every original PFK return\n"
         "\t * and dereference. Never dereference the mapping for logging.\n"
         "\t */\n"
         "\tpage = bio->bi_io_vec->bv_page;\n"
         "\traw_mapping = (unsigned long)READ_ONCE(page->mapping);\n"
         "\tif (PageTail(page)) {\n"
         "\t\tstruct page *head = compound_head(page);\n"
         "\t\tpr_emerg_once(\"S45f PFK: tail index=%ld flags=%016lx head_flags=%016lx slab=%d raw_mapping=%016lx head_mapping=%016lx\\n\",\n"
         "\t\t\t(long)(page - head), READ_ONCE(page->flags),\n"
         "\t\t\tREAD_ONCE(head->flags), !!PageSlab(head), raw_mapping,\n"
         "\t\t\t(unsigned long)READ_ONCE(head->mapping));\n"
         "\t}\n"
         "\tif (raw_mapping == 0xdead0000ffffffffUL)\n"
         "\t\tpr_emerg_once(\"S45f PFK: poison raw_mapping=%016lx tail=%d flags=%016lx bio_size=%u\\n\",\n"
         "\t\t\traw_mapping, !!PageTail(page), READ_ONCE(page->flags),\n"
         "\t\t\tbio->bi_iter.bi_size);\n\n"
         "\tif (!bio->bi_io_vec->bv_page->mapping)\n\t\treturn NULL;"),
    ]
}
updates={}
for name,edits in plans.items():
    p=root/name
    old=p.read_bytes()
    data=old
    for before,after in edits:
        before,after=before.encode(),after.encode()
        if data.count(before)!=1:
            raise RuntimeError((name,"non-unique or missing anchor",before, data.count(before)))
        data=data.replace(before,after)
    updates[p]=data
    print(name,blob(old),"->",blob(data))
for p,data in updates.items():
    p.write_bytes(data)
print("Original PFK decisions preserved; PSI unmodified. Logging uses existing printk/Samsung/pstore paths.")
