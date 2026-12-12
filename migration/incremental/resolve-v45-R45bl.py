#!/usr/bin/env python3
"""R45bl: batch overlapping conflicts and remove verified duplicate definitions."""
import collections,csv,hashlib,pathlib,re,subprocess,sys,zipfile
stage,report=map(pathlib.Path,sys.argv[1:3])
old,vendor,new=sys.argv[3:6]
def git(*args):
    return subprocess.check_output(['git',*args])
def index():
    d=collections.defaultdict(dict)
    for e in git('ls-files','-u','-z').split(b'\0'):
        if not e:continue
        m,p=e.split(b'\t',1)
        mode,oid,slot=m.decode().split()
        d[p.decode('utf-8','surrogateescape')][slot]=(mode,oid)
    return d
pat=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
def digest(b):
    return hashlib.sha256(re.sub(rb'(?m)^([|>]{7} (?:parent of )?)[0-9a-f]+( \(Cumulative upstream release delta v4\.4 to v4\.5\))',rb'\g<1>DELTA\g<2>',b)).hexdigest()
def change(b,a,c):
    assert b.count(a)==1,a
    return b.replace(a,c)
# Explicit, individually reviewed conflict selections. All omitted blocks remain intact.
choices={
 'arch/arm/Kconfig':{3:'t'},
 'arch/arm/Kconfig.debug':{2:'t',4:'t'},
 'arch/arm/mach-s3c64xx/dev-audio.c':{i:'t' for i in range(1,7)},
 'arch/x86/kvm/x86.c':{1:'o'},
 'arch/x86/power/cpu.c':{1:'o'},
 'drivers/hid/hid-sony.c':{1:'o',4:'o'},
 'drivers/input/joystick/xpad.c':{1:'o',2:'o',10:'t',12:'t'},
 'drivers/net/usb/qmi_wwan.c':{1:'o',2:'o',3:'o'},
 'drivers/net/wireless/ath/ath10k/core.h':{1:'o'},
 'drivers/net/wireless/ath/ath10k/htt.h':{1:'o',2:'o'},
 'drivers/net/wireless/intel/iwlwifi/mvm/tx.c':{1:'t'},
 'drivers/nvme/host/pci.c':{},
 'drivers/target/target_core_transport.c':{4:'o'},
 'include/linux/cgroup-defs.h':{1:'o',2:'o'},
 'include/net/sock.h':{1:'t'},
 'init/Kconfig':{1:'t'},
 'kernel/cgroup/cgroup.c':{5:'t',20:'o'},
 'kernel/sched/fair.c':{},
 'kernel/workqueue.c':{1:'t',2:'t',3:'o',4:'o'},
 'net/core/filter.c':{4:'o',16:'o'},
 'net/ipv4/udp.c':{5:'o'},
 'net/ipv6/udp.c':{6:'o'},
 'net/ipv6/tcp_ipv6.c':{3:'o'},
 'net/mac80211/rx.c':{1:'o',2:'o',3:'o'},
 'security/selinux/hooks.c':{6:'o'},
 'sound/core/compress_offload.c':{1:'o',2:'t'},
 'sound/soc/sh/rcar/rsnd.h':{2:'t'},
 'sound/soc/sh/rcar/src.c':{1:'t'},
 'tools/lib/bpf/libbpf.c':{1:'o'},
}
def dedup_function(b,name,keep='first',normalize=True):
    # Only for specifically reviewed adjacent top-level function copies.
    rx=re.compile(rb'(?m)^static (?:inline )?(?:[\w* ]+\n)?[\w* ]*\b'+re.escape(name)+rb'\([^;{}]*?\)[^;{}]*?\n\{.*?^\}\n',re.S|re.M)
    ms=list(rx.finditer(b))
    assert len(ms)==2,(name,len(ms))
    a,c=ms
    assert not b[a.end():c.start()].strip(),name
    assert b'<<<<<<<' not in a.group()+c.group(),name
    if normalize:
        assert re.sub(rb'\s+',b'',a.group())==re.sub(rb'\s+',b'',c.group()),name
    if keep=='first':return b[:a.end()]+b[c.end():]
    return b[:a.start()]+b[c.start():]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        pick=choices[p].get(i)
        return m.group() if pick is None else m.group(1 if pick=='o' else 3)
    out=pat.sub(resolve,b)
    assert set(choices[p])<=set(range(1,i+1)),p
    if p=='arch/arm/mach-s3c64xx/dev-audio.c':
        assert out.count(b'.dma_filter = pl08x_filter_id,')==6
    if p=='arch/x86/power/cpu.c':
        assert out.count(b'#include <linux/dmi.h>')==1
    if p=='drivers/hid/hid-sony.c':
        # Both functions form a repeated two-function sequence, not adjacent copies of each individual function.
        rx=re.compile(rb'(?m)^static inline void sony_send_output_report\([^\n]*\)\n\{.*?^\}\n\nstatic void sony_state_worker\([^\n]*\)\n\{.*?^\}\n',re.M|re.S)
        a,c=list(rx.finditer(out))
        assert not out[a.end():c.start()].strip()
        assert re.sub(rb'\s+',b'',a.group())==re.sub(rb'\s+',b'',c.group())
        out=out[:a.end()]+out[c.end():]
    if p=='drivers/input/joystick/xpad.c':
        clean=pat.sub(b'',out)
        assert clean.count(b'{ 0x045e, 0x02d1,')==clean.count(b'{ 0x045e, 0x02dd,')==1
    if p=='drivers/net/usb/qmi_wwan.c':
        for token in (b'enum qmi_wwan_flags {',b'enum qmi_wwan_quirks {',b'static void qmi_wwan_netdev_setup(',b'static ssize_t raw_ip_show(',b'static ssize_t raw_ip_store('):assert out.count(token)==1,token
        assert b'dev->driver_info->data & QMI_WWAN_QUIRK_DTR' in out
    if p=='drivers/net/wireless/intel/iwlwifi/mvm/tx.c':
        # A successful segmentation call can return NULL (no split); keep the original skb in that case.
        out=change(out,b'\telse if (next)\n\t\tconsume_skb(skb_gso);',b'\tif (!next) {\n\t\t__skb_queue_tail(mpdus_skb, skb_gso);\n\t\treturn 0;\n\t}\n\tconsume_skb(skb_gso);')
        assert out.count(b'static int iwl_mvm_tx_tso(')==1
    if p=='drivers/nvme/host/pci.c':
        out=dedup_function(out,b'nvme_dev_map',keep='second')
    if p=='drivers/target/target_core_transport.c':
        # Equivalent bodies except vendor lockdep assertion versus upstream spinlock/IRQ assertions.
        rx=re.compile(rb'(?m)^static bool\n__transport_wait_for_tasks\([^;{}]*?\)[^;{}]*?\n\{.*?^\}\n',re.M|re.S)
        a,c=list(rx.finditer(out));assert not out[a.end():c.start()].strip()
        ca=c.group().replace(b'\n\tassert_spin_locked(&cmd->t_state_lock);\n\tWARN_ON_ONCE(!irqs_disabled());',b'\tlockdep_assert_held(&cmd->t_state_lock);')
        assert re.sub(rb'\s+',b'',a.group())==re.sub(rb'\s+',b'',ca)
        out=out[:a.start()]+a.group().replace(b'\tlockdep_assert_held(&cmd->t_state_lock);',b'\tlockdep_assert_held(&cmd->t_state_lock);\n\tWARN_ON_ONCE(!irqs_disabled());')+out[c.end():]
    if p=='include/linux/cgroup-defs.h':
        assert pat.sub(b'',out).count(b'\tint level;')==1
    if p=='include/net/sock.h':
        assert pat.sub(b'',out).count(b'#include <linux/wait.h>')==1
    if p=='init/Kconfig':
        assert pat.sub(b'',out).count(b'\nconfig CGROUP_SCHEDTUNE\n')==1
    if p=='kernel/cgroup/cgroup.c':
        clean=pat.sub(b'',out)
        for token in (b'static int notify_on_release(',b'struct cgroup *cgroup_get_from_path(',b'void cgroup_sk_alloc(',b'void cgroup_sk_free('):assert clean.count(token)==1,token
    if p=='kernel/sched/fair.c':
        stub=b'static inline int\nupdate_cfs_rq_load_avg(u64 now, struct cfs_rq *cfs_rq, bool update_freq)\n{\n\treturn 0;\n}\n\n'
        gap=b'#define UPDATE_TG\t0x0\n#define SKIP_AGE_LOAD\t0x0\n#define SKIP_CPUFREQ\t0x0\n\n'
        out=change(out,stub+gap+stub,gap+stub)
    if p=='kernel/workqueue.c':
        assert out.count(b'static int wq_select_unbound_cpu(')==1 and out.count(b'wq_watchdog_init();')==1 and out.count(b'cpu = wq_select_unbound_cpu(raw_smp_processor_id());')==1
    if p=='net/mac80211/rx.c':
        assert out.count(b'static bool requires_sequential_pn(')==1 and b'entry->key_color != rx->key->color' in out
    if p=='sound/core/compress_offload.c':
        assert out.count(b'case _IOC_NR(SNDRV_COMPRESS_IOCTL_VERSION):')==1 and out.count(b'case _IOC_NR(SNDRV_COMPRESS_GET_CAPS):')==1
    return out

rules=r"""arch/arm/Kconfig 3 2 100644 34e1569a11ee322a0a020bdfe0c9b801b6b58c12 22f2c43371a1df2dda8d8fe356c5a5d804e25009 4f799e567fc870502ae147f3c26c5bb402315a9d 639962996a9f10f0ee811c75855d9cbf4bb40d1e2f0e031375187b4f6407116a 33f85fdf28d56b43609f820c56b773fad2268b2dd5d5f60b0896d4cade252370 1b1d68578a110aa78581c3b6137d7aa4e1b1c29bfa00ac04edc4e490e00a5248 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
arch/arm/Kconfig.debug 4 2 100644 259c0ca9c99a8f510410d3b1e9f2dd40707555ca e58df8773c6507341b4e9732d3f377217d6eb7f8 c6b6175d020329ac74eeefb0eebf1a6c353d6ea8 0fd8b1fd9c55a78a7190d1d5cfec4d3df058004a4c492957b57e6e63ce813edf 3fc6beaa0d141884c3f47735e638acdb4e079bbd5f19d5b066994fc1eb485bc2 abfb0d9ab6b8e6e2d96f9a4a4afa3279632cf8c58bab8dbb564921288f3415f8 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
arch/arm/mach-s3c64xx/dev-audio.c 6 0 100644 ff780a8d8366fbe5463b665ea3d53c14d797a569 9a42736ef4ac9e3e3039b1a5ae31b1d66d020245 b57783371d525976946f3f47a2b37933308756f9 5ee988c9b188ba08edf68b9d63d0ee20764042d5664658e86835e8f534077f9b 42589686b7d8f62b95e8045cff6794252355217081cbfaee15a58cbf2b04397c 802e7120f221ef9329ba8c2f937b088bb3a756287419909125a4f9984253366b Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
arch/x86/kvm/x86.c 2 1 100644 97592e190413fd741fdd802646d62f1c3cde1e62 10cf726990adeece12ad37bdbaa534aed506b3c2 eaf6ee8c28b8f1619e7404bfd7efbf78beecc574 fe2308c6ce0d4cc7c4416161090426bebb6763ab404d3ce1ab290233e5f513c6 373377f58f7e6bc01fce68024d0fabfc93b138d3bcb2d1f2f00b29fc58c66906 268d716398944269ff24eb5f43b23acbe6ee7204543ef8693d353b6f68a125ac Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
arch/x86/power/cpu.c 3 2 100644 9ab52791fed59e3ab2e531611037c4ed9dc7bde3 871b8ac1033a4238d5df8e9a28b20ab9936e78e3 d5f64996394a97a293aa90149aee54a9636bc6de a7df837a4a096ed32c3e9c0fbf0e37335f04a6d14375c10e001486dca82867de 1f0a662ee241796c193fea90948ffd98a3fd32122b3e963f97dbf056de9d7714 5e2b044ae75db36ecf9da98869a22ebf03d1126e1002cdd6047ad1749487d12c Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
drivers/hid/hid-sony.c 7 5 100644 774cd221056659f5bacd480b8b07744c1a5a138f 353629aab49aec256ef7bdf96137fca2603e2ab5 9b8db0e0ef1cdd6c3b2b050d87a50cb32e18ce1d e2b1f662417b57c248e3b896d5c4712e4fe70dee2a2849744cc622be7dd76445 284beed66bcc363089c7f49937148a4dd68c0b820f3a7aa58184cbca08127e4a b3f75a41cc06ada4d6090784209e8fa4964631629390caa3ebd760a994849a12 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
drivers/input/joystick/xpad.c 12 8 100644 fd4100d56d8c5509986be23e40d2af137cd840b1 566169f2f228ec43b8583a899d30090fae718bc0 e8a84d12b7fffe812cd329a88da26f6922c219af fd4ca2cbce43fa8f82d24cc7e91fa94eff30c62478e9cb5d76600eadd22e286b 7056ed8c8d577944a4f3f77faa0bed3445978b6c61940ef5863f028e23da87c2 fdcedd163dc634e4e8217a15c9fbe099dbcba69aedad32c017f436a0de3ad140 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
drivers/net/usb/qmi_wwan.c 3 0 100644 5fccc5a8153f4d0f73f0fb212912302c19679c27 0ef49d6a027b2d33e771f00ae23bebb180c8b604 a3a4ccf7cf5272530ac8addf182c479feffd47fc a9d2fd881ef4b6d004f930a998c067871bd28ef08ada836be7ea8b4f0bf3698b e6a507b4b0bd82eaeb115ea3921d7a2872a2cf8298b91b12b76871c7ceca1c19 801d82063c4280ad5d1791a0af47745e3f7704641daba327bd3bcafd9ef71a84 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
drivers/net/wireless/ath/ath10k/core.h 2 1 100644 858d75f49a9ffe5b1ea9e511d834bd3a5815e3de aeeeac2388fe3f0e48ede5c70c2bfa2879162ff1 7840cf3ef7a64399640129f700f6bdba42a776e8 66493e4d369f217e28dae94b7130bc5c2a595158129c4e414680d13b0cd54980 8cc7b14e03b4e1dcad2b93825f5561387a86159d0f56100ccc5ff906fbfb4c7c 64f4578320a7766260e5823e9e49446439d82f15b283a170f09dd9e1dad6d93b Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
drivers/net/wireless/ath/ath10k/htt.h 2 0 100644 2bad50e520b5bd2338ab479b13127aefe2dc0cf5 6377c4ef427c1b8b45e4823549d279f1dbe7d9fd 47ca048feaf02e097199c4affcd28081c24b879d d67d53865278a47720f77237bf60221e006095b6b58c946ef96cf56cdcfb5615 05107c4726ebf945e611b68f879a6712e7349911765090865330e043a2a6684c 5626f68e5139d0efd1c123c92174abff47c36b4ddac8a865ec704bc4fc9b4857 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
drivers/net/wireless/intel/iwlwifi/mvm/tx.c 1 0 100644 c652a66be80353532a215f6b728d6d847d50825d f7239c90ce28d6b8d58647ecfe3102249a0913aa a040edc550570a11373ed30b4916b7930c7fa832 c4f7baf9fbcff43ce1122b1425e05728f8e612012bfabed15c8cf7c37404ee38 3f0f748c7cf3e3ca5ad86f846047f6c9304d2d623c5eb645e5c22d04d6b13d20 7f0f57f67a6f48c0ff4eb21e074166fd805d79234728c069820fec96067b455b Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
drivers/nvme/host/pci.c 15 15 100644 0c67b57be83c4630a89c670acbbd150b65ec667f cf4bded49c341fd7fbd4d5cd5c0c0e6b12ac7b30 680f5780750cffa45efc93101fb60eb744fdd04c 8673c900444bd4fab6fa227eaaa6c6255d26bcb66b9a9f554855fc0beb9fad21 381f1b37bff287f0309829a70ec94b1c59567791d87b99f4ba1634f551aa440c 8fda9a4223ba0129ee02ec1ce23c557f71ee703eda9f8a6bec61c08f406aa852 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
drivers/target/target_core_transport.c 9 8 100644 4fdcee2006d1698f4b4e8689c7976ea161a34685 3902f2729350876058753da9ac59dc9a7a6b0b5d 867bc6d0a68a3ecfbd1aab610f01ff73614b3305 f9cbec26199eb7031d472b3c5e5b3596950288edebece099f9bb7ad27f702286 a9424147cf6adff1a738b8b75a402d2ded09d3e0edcd36694bd28224c45704e9 bdc429a91a57751bbca1f8ed41107c9e24da226e5112a7ff448ba7caff46cafc Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
include/linux/cgroup-defs.h 3 1 100644 06b77f9dd3f2052ac87f970b8aa8c195b78f7ada f8426a4212b4e60de48e5f16ad24cb22704146b5 789471dba6fb30f15c752fbca46ddbefe5bfe850 231b414d28782ab36458a88dbdf045232c88a783a276ced808d86b2c47968aaf cbba82dccfc06a249578d90fc9c12f8b808659e329bea3ae07d2a75ee97e0663 4d0895fb052c02dde4808f96130ffe299a98b183153df8e5af221614b4bd4f62 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
include/net/sock.h 9 8 100644 14d3c07340079b7a3e9de54ee635011589247ffd bf5ce773f5f19c23ec97fe229d20552ce30717cc f5ea148853e2f76257aca80a4aef65a30d587538 a3ed8543ad9e22080ef94baf496b1bdfa8c5d43636992e6839ea8d1c84ad28a3 f7858d34cf6abeb553c09b289c3ecd0853a3e3e480a3c065c447d357beb2c82e 703b58e41fb2e45cfc9928b2dc558dbc10957e5ac103091959d7a1f23a4b6f61 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
init/Kconfig 5 4 100644 235c7a2c0d2004f1121b7d98f4140683ab45ef53 c90d7f6acb32cd963177e100c6acadec9f1dccc5 22320804fbafdc57b7228b68392199657a7c2f49 6968b8305945057115b7548445bd7a44bfaa4862f61d2aad9e133025053214bd 9d5f9cfa3870285c8de22e3f1a2e4a09c1224e1394cf7f72c00f0b86c03ed3c3 1fff891dc027eb8273c7c0245dd082a3d7cd9367901fdd84727bb76c62fd75aa Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
kernel/cgroup/cgroup.c 20 18 100644 470f6536b9e8cfb029eedb5ecdb3c3e8c3c341be de5a875c3f16a1af9d258a9717434ab6847453d7 d27904c193daa1d8a8680522093254cfde376177 271f7c20bb022b880fb748bd73346571d1ee1db53fcfb4d406900a760e778393 73de7cac1900d27b69e2080be70c19fd7662bda91061b1b83c655262d64b9d72 80c6fec27e9cf2cf5ad14006ddd770e85a46f4de91e525029f25f84fb8b283b4 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
kernel/sched/fair.c 3 3 100644 cfdc0e61066c20b926e0d5ca7ed5d9732a1c903b cfeb13f3a94469f46347fee8f8a02ba8670b000b 56b7d4b839476b6ed1692e786abe9ed6cda64a5f 871df2143f36f678df0d312414302248c389cb212504fdd3ca107b7f71b51456 dcb8679f9b8996c48f9118fdfbf95cd57dc2dd83deaf06dbe922a8118ca4481f 590734162157ea4c44b02441a2360aab03b127e161169e8c0bedf19aa1a5e03c Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
kernel/workqueue.c 4 0 100644 c579dbab2e36ab20dd94a5f753a480df17ae28ff 1e55f7cc717f690adb26917114b31272a40fe2e5 7ff5dc7d2ac5f47395bc3be8484c642c5d577b6b 0a5f09879ce84fa8884399b0a2145e4a3876f416feb317116e447bc9b2424090 a029b01d92be0b6cab6729bfe22a1a46e1c19c3426c117e35617e99d153ffb59 fcb61885ec66a8d10a31e27b82b7dbbabbada3ff1c364985f3150873c704749a Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
net/core/filter.c 17 15 100644 672eefbfbe99fff2ade1bd2a095fb2366a2d2c0b 9c77ae77fa0ce489ec0f13dbe623434d95bf0640 bba502f7cd575692a9ed795f83d2fdedf2428ed6 f0b2cb631781378203489f4cfddb30c19f3da722ed671b1d34ef7efe5957f1a4 f77e6dcddc5153f04ff5748232661ba05741ec70aa19c17e1ab3e87452bfe0ac 7383b1f9933a3583561db42ea986f41b42f907b903348d8e8f1df59b0bca66fe Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
net/ipv4/udp.c 15 14 100644 c43890848641948b1e9c55244614ac9a48756753 5dbe1ccd9a93680605e226fbae104a81f5acd407 95d2f198017ef1a6db687ddfe405a13830a37f3f b77edfdbce4d275cd64134ba563a826d5b44d3bbb3630c79cff438d9aa51330b 6e68ed444cd3403378bf9f0478af0d7fde6f273295a3e6c41d2f1785b271fed3 0d1078d83c5f5a04a822179cb972915d2431f568855543f172923aff3881ff89 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
net/ipv6/udp.c 12 11 100644 9da3287a392370a5c05c538a30613f8ce74f8de1 ede1fc66eb1aa0c43996c4b254bbfba1f61e90c5 422dd014aa2ce9b27263eed4612ff156271d982f ff4dfcd0e0e54f3b133d7db6ba99b882ae7444344613beff20b7d43c57ffae11 020afa2e240983061dca2fe6b4cd80f37403e12b0d9ae1d403328956cf6df582 a0a11757b5ca67005142fd7d7fc761a332294d9010d09edf2863ea2e46356e1e Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
net/ipv6/tcp_ipv6.c 4 3 100644 6b8a8a9091fa113ee28906c570e78811e6f29815 62e33c6367d8581bc3ac9bb9d240d76266fe9915 5c8c842730286ea4212222769d124f9e3d611333 9c99882b20f4f2fa055387eb66a15a1271b576f3f00b38403b4dff0dbf8a5043 099d800a740acd6b72b87784dd5fa53ff04625047a6efd9d21048e46c7146a33 b777ed36fa94eea4ca0caf400b05a19c670d5d988d552d2d6a29361fe1d38456 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
net/mac80211/rx.c 3 0 100644 82af407fea7a094db5f08e6426ae670a4cab3729 65f81798d1de112d094518beeebeff791af8ac1a 60d093f40f1d16de32b1bb962b25ddb12f9a1b72 0ad4b0b56eb6beca418a6b9ff780bd75d393d4bd72d1a0c5fb69bc02730ca6f8 a14370fa85e6ddc02626456b96d9344cd73daa5421cf25a1dac329306da47c34 42fc227b8fd0dbebc4008b50bc485cfc504831fc0fd23e026c4ab9841e035c09 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
security/selinux/hooks.c 13 12 100644 d0cfaa9f19d08034a3c3600d8381ed166a369388 bf0eeb17cca1803269c7160500d9684d236115cc f1ab71504e1d59e1c6aaa7c0d22870e371ec85b3 0dac8bee4da40661e4387f27624983071ad72ce4c2abe0da44334341dc7424ad 282f7e4afc7756b99cb43fb33c9e2b9bad842e1fc13dca683b424371901af0ef 0d58e4a986fcfc78f45a3be1fd4561400c03c30654b456f7384466888cb61823 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
sound/core/compress_offload.c 2 0 100644 b123c42e7dc8995be7fc948952500f74508f5034 6352bf07cb2ee19b6fae64f85c4d42a16fcc132a 7fac3cae8abd0a232a3d7a1c2563999495df6ec2 fb12bc8319f4bc3fb36b9636b4fd235646452757e5089c6f0dd557ed73320142 921f02e0b7385c5b2e29b6b2b5ee5843b9fbd08e03120051433f4154dd3a5a47 433f4e23f0627159b67661148b042362f895d2a016831425556a99cac3b771c6 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
sound/soc/sh/rcar/rsnd.h 2 1 100644 08532987852516cea79ed04051bf9b7ba62f3e51 5976e3992dd1c12df4091e4bde4511bf7ef0c741 317dd793149a7feb5279e2f665385a564c594469 e5caa3455a53753ddcf0a0e3280568ca86df4e801b9ee3ced27e0ebdf493e1c8 7662efd9375af2a3140e10c3f34d2085bee8d37abf1af8848e4a7643aab6e29b f7a0f030925f172dc38734a7ac682c36a267c5c4501c294d40b1a1bbae72217a Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
sound/soc/sh/rcar/src.c 11 10 100644 68b439ed22d7f4bb065bae68db731c4a844d40ac 68d46e1d95b8aff562729cf98ebda98f6102e6d5 5eda056d9f20ed8ef3137da612c63ae9d2cba067 d206830e307ac35e0b4b7544f8b63207ce526c0800f24c5639c9bbd9f979e6d0 69bff0bc717c67e5225cb63dc50ea50d8a559e687921488622ea1f6b98e62757 0f928cd5cfa52f348e7125fc40b3d915d2bff895a66e098969381986e7512a57 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks.
tools/lib/bpf/libbpf.c 15 14 100644 e176bad19bcb73689665ea9bd083075dff0e73fa 3b356c3ecf617cf3bb0f288146fb0a0c045e0f43 8334a5a9d5d7f55e97144e1d7462c52deec02e02 45b09dfdcaa1508274b6023f79aba1333e9ba639975c57694d2a650b2dc57607 d3b6d3bd59463629cf00f96c17469e52bb4e67a299a529025ecff6d234910a24 6f9fdc2178cbdd51ddf46e7ac9e017dda5cd12b8ee7897ddd1cc26cd8df77f28 Individually reviewed overlapping alternatives and/or duplicate code; preserve unrelated unresolved blocks."""

before=index()
assert len(before)==250
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,mode,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',10)
    n,left=int(n),int(left)
    assert before[p]=={str(i):(mode,oid) for i,oid in enumerate((a,c,d),1) if oid!='-'},p
    b=pathlib.Path(p).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==n and digest(b)==inputhash,p
    assert hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest()==blockhash,p
    b=transform(p,b)
    assert digest(b)==outputhash,p
    for marker in (b'<',b'|',b'>'):
        assert len(re.findall(rb'(?m)^'+re.escape(marker)+rb'{7,}(?= |$)',b))==left,p
    assert len(list(pat.finditer(b)))==left,p
    out[p]=b
    if left==0:complete.add(p)
    blocks+=n-left
    records.append((p,n,left,blockhash,inputhash,outputhash,reason))
assert len(out)==29 and len(complete)==7 and blocks==49
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45bl.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==243 and remaining_blocks==1173,(len(after),remaining_blocks)
summary=(f'R45bl_staged_files={len(complete)}\nR45bl_partial_files={len(out)-len(complete)}\nR45bl_reviewed_blocks={blocks}\nR45bl_remaining_conflicted_files={len(after)}\nR45bl_remaining_text_blocks={remaining_blocks}\n')
with (report/'result.txt').open('a') as f:f.write(summary)
# Export exact conflict blocks, context and index identities for every
# subsystem. No additional automatic resolution from this diagnostic.
# Keep full conflicted working copies as individual entries, within a
# 32 MiB uncompressed budget; oversized files receive a marker inventory.
budget_all=32*1024*1024
used_all=0
coverage=[]
with zipfile.ZipFile(report/'all-conflict-review.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for path,d in sorted(after.items()):
        f=pathlib.Path(path)
        if not f.is_file() or f.is_symlink():
            coverage.append((path,'missing-or-nonregular',0))
            continue
        b=f.read_bytes()
        if b'\0' in b:
            coverage.append((path,'binary',len(b)))
            continue
        if used_all+len(b)>budget_all:
            coverage.append((path,'budget-excluded',len(b)))
            continue
        z.writestr('merged/'+path,b)
        used_all+=len(b)
        coverage.append((path,'included',len(b)))
with (report/'all-conflict-review-coverage.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','coverage','bytes'])
    w.writerows(coverage)
# Retain source/header cluster export.
original_trees={}
for rev in (old,vendor,new):
    d={}
    for entry in git('ls-tree','-r','-z',rev).split(b'\0'):
        if not entry:continue
        meta,p=entry.split(b'\t',1)
        mode,kind,oid=meta.decode().split()
        d[p.decode('utf-8','surrogateescape')]=(mode,oid)
    original_trees[rev]=d
# Include key dependent headers and current source in the next review.
budget=24*1024*1024
used=0
included=set()
with zipfile.ZipFile(report/'next-review.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    def add(p,b):
        global used
        if p in included or used+len(b)>budget:return
        z.writestr(p,b);included.add(p);used+=len(b)
    for p in sorted(after,key=lambda p:(0 if p.startswith('mm/') else 1 if p.startswith('include/linux/') else 2,p)):
        if not p.startswith(('mm/','arch/arm64/','include/linux/')):continue
        for slot,(mode,oid) in sorted(after[p].items()):
            if mode in ('100644','100755'):add(slot+'/'+p,git('cat-file','blob',oid))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
