import pathlib, re, hashlib, sys
root=pathlib.Path(sys.argv[1])
expected = [["include/media/media-entity.h","fe485d367985650a1c4a88ff86e1c10b71d82ea3","28ca7729622090db90cdca773692f4900e3cf13c"],["drivers/media/media-device.c","8d5dec40622a0c669d4a1abcab0470040e59a3b0","b04c1b5704c3eaaa3063595f29ec42a38463e891"],["drivers/media/platform/msm/camera_v2/camera/camera.c","3985df7802167e4c56c3c134421fdda4804c71ed","0a2e81f60f2cb034115e21eeb33b672a22a8964d"],["drivers/media/platform/msm/camera_v2/isp/msm_isp.c","92cbe8999d9f80167560e36621332412f1e08c33","ee375903f42922348d826236c4b03677d891efe5"],["drivers/media/platform/msm/camera_v2/ispif/msm_ispif.c","b3604b051461fd3213ed493537c2f8a07337f7dc","14f758798278f66daccc5880bb6efe084dfecb8b"],["drivers/media/platform/msm/camera_v2/msm.c","2b8475834edb654429b7c91c9c9ec26f40f569ee","d530bc3362f200277555df6b10810018e2f64541"],["drivers/media/platform/msm/camera_v2/msm_buf_mgr/msm_generic_buf_mgr.c","d75841eb1c96c2ab95dac9edb1fd37cf3e5822e8","5b18c1d8300b44cc03aeba5101f5360c822636c3"],["drivers/media/platform/msm/camera_v2/pproc/cpp/msm_cpp.c","d3cdc523f89f66cbb519622fd6de00ce032eab1c","8e45d311721b878e83d8617b97bd3703c01c8c80"],["drivers/media/platform/msm/camera_v2/sensor/actuator/msm_actuator.c","699c8cb866548c962d8158e1fd33df861a64638a","d41d114fe1f8ecfc798d9303613b4b4beb6f0f56"],["drivers/media/platform/msm/camera_v2/sensor/csid/msm_csid.c","eb8410acac3d7daa555b69eb6c72a9c1cd284366","839ddfcda55bceb10347105e885b6f665265a599"],["drivers/media/platform/msm/camera_v2/sensor/csiphy/msm_csiphy.c","26db5f2d2ee9630479b1e9318a8b9df6122f6363","7cb949791ffe5193d3afc51a4a8101625dacc6fe"],["drivers/media/platform/msm/camera_v2/sensor/eeprom/msm_eeprom.c","0ded731986a22a4bee5418e0f3f17c07d88375d0","cb62c6b624e4f34fe920e7eae57b67448ff47161"],["drivers/media/platform/msm/camera_v2/sensor/external/msm_companion3.c","026f4537094b12a3a5fdae71dc0cf8b16deb4f99","f65bea1174a894f527ca94a686495cb8fdbce342"],["drivers/media/platform/msm/camera_v2/sensor/flash/msm_flash.c","93a90458deb1f69887fe3be601e4ade50ba7ecf6","e6a911bc167ad6f67671d96fcc6df5d5bc3ced3e"],["drivers/media/platform/msm/camera_v2/sensor/ir_cut/msm_ir_cut.c","2516914e4b53660f4b75f5aeeea321aa3cf5ef02","91dba8efcfe60c520d59bbee654b4986a6cf0362"],["drivers/media/platform/msm/camera_v2/sensor/ir_led/msm_ir_led.c","9af7abc5cd04ff7d085ba9537ad4a17bc962152c","331c2b81d0826ee90892522516df56f3764adf67"],["drivers/media/platform/msm/camera_v2/sensor/msm_sensor_driver.c","cbf3f2ea77c21a9f6897febda0718240799f4990","3ade1a006d567504bdac632b59c4f527e3aee611"],["drivers/media/platform/msm/camera_v2/sensor/msm_sensor_init.c","e401234d4d952aedf81e02db569c50b45c20cc5c","8dee1679cf45b94d4ff0898e4950be75f1df0e19"],["drivers/media/platform/msm/camera_v2/sensor/ois/msm_ois.c","470ca2e851f59136a65891b083f2eaac3b146a95","7afc7bd80f7865f7acb8b7c3300f03f8d320b7e1"],["drivers/media/platform/msm/camera_v2/msm_vb2/msm_vb2.c","4bb0232d24052fed5bb279c20e08e76f311be14c","d3a1e9c52aa36beac593c06660fec8d500ebd56a"],["drivers/media/platform/msm/vidc/msm_vidc_common.c","af5e8a662a6fad4a365746edeedcc4e8fac2ed6c","af638f4b68d3041d6b38fd900e6edc69588428c8"],["drivers/media/platform/msm/vidc/msm_vidc_common.h","ef1898dd36c325248355ff1121268a719a05e730","d6338192cace9444b8446d266036fef6b28b8f4f"],["drivers/media/platform/msm/vidc/msm_vdec.c","a04553424029ad0cc5b8fa74539442dd5732aa4d","5ad396cbfe326cd2894739ba75a18561fa9808c7"],["drivers/media/platform/msm/vidc/msm_venc.c","bc0f6d3ca1a0a3789f79e5992b4732ba7f56d939","cb0965e4254687c2b00c98e2104d2f151298a08c"],["include/media/videobuf2-core.h","52c7dabf7ab1c0f641caec8ef472247055784c08","e0b0fed197f53d48d51d96b82c186bbed668c8a9"],["drivers/media/v4l2-core/videobuf2-core.c","09197ae0107c34b9aa82bf6d2ecc9183398b78f0","5475c979b06135fcd731613b26d7da80dbc37230"],["net/bluetooth/l2cap_core.c","85c2b928d53ab02389ae32d81e34f8b5e90abbb3","02a0a47f2d9802e4d671f6db16dfb9f30b0c0c6d"],["drivers/usb/gadget/configfs.c","0dad15cf125ea903359a41bc4a1709f882408052","d2a1592b0e4df036bccb2189206f53162c94c654"],["drivers/staging/android/ion/ion_cma_heap.c","f7e60c1597b820245872d5df02037ee49fa9a6f0","c2ce0ea646032e516d65fc82e9ee324fcc349924"]]
expected = {name:(before,after) for name,before,after in expected}
updates={}
def change(name, edits):
    p=root/name
    old=p.read_bytes(); new=old
    for a,b,n in edits:
        assert new.count(a)==n,(name,a,new.count(a),n)
        new=new.replace(a,b)
    updates[name]=(old,new)
def digest(b): return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
for name,(before,after) in expected.items():
    assert digest((root/name).read_bytes())==before, name
# Preserve vendor media entity metadata for legacy media enumeration.
change('include/media/media-entity.h',[(b'\tu32 function;\n\tunsigned long flags;',b'\tu32 function;\n\tu32 revision; /* vendor legacy media enumeration */\n\tu32 group_id; /* vendor legacy media enumeration */\n\tunsigned long flags;',1)])
change('drivers/media/media-device.c',[(b'u_ent.revision = 0;\t\t/* Unused */',b'u_ent.revision = ent->revision;',1),(b'u_ent.group_id = 0;\t\t/* Unused */',b'u_ent.group_id = ent->group_id;',1)])
for name in sorted(expected):
    if not name.startswith('drivers/media/platform/msm/camera_v2/'): continue
    p=root/name
    old=p.read_bytes()
    if b'media_entity_init(' not in old: continue
    new,n=re.subn(rb'media_entity_init\(([^,\n]+),\s*0, NULL, 0\)',rb'media_entity_pads_init(\1, 0, NULL)',old)
    assert n==old.count(b'media_entity_init('),(p,n)
    new=re.sub(rb'\.entity\.type(\s*=\s*)MEDIA_ENT_T_V4L2_SUBDEV\b',rb'.entity.function\1MEDIA_ENT_F_V4L2_SUBDEV_UNKNOWN',new)
    new=re.sub(rb'->entity\.type(\s*=\s*)MEDIA_ENT_T_DEVNODE_V4L\b',rb'->entity.function\1MEDIA_ENT_F_IO_V4L',new)
    assert b'MEDIA_ENT_T_V4L2_SUBDEV' not in new and b'MEDIA_ENT_T_DEVNODE_V4L' not in new,(p,'legacy type')
    if p.name=='msm.c':
        assert new.count(b'rc == media_entity_pads_init')==1
        new=new.replace(b'rc == media_entity_pads_init',b'rc = media_entity_pads_init')
    if p.name=='msm_generic_buf_mgr.c':
        assert new.count(b'bufs->vb2_v4l2_buf->timestamp = buf_info->timestamp;')==1
        new=new.replace(b'bufs->vb2_v4l2_buf->timestamp = buf_info->timestamp;',b'bufs->vb2_v4l2_buf->vb2_buf.timestamp =\n\t\t\t\ttimeval_to_ns(&buf_info->timestamp);')
    updates[name]=(old,new)
change('drivers/media/platform/msm/camera_v2/msm_vb2/msm_vb2.c',[(b'vb2_v4l2_buf->timestamp = *ts;',b'vb2_v4l2_buf->vb2_buf.timestamp = timeval_to_ns(ts);',1)])
change('drivers/media/platform/msm/vidc/msm_vidc_common.c',[(b'vbuf->timestamp =\n\t\t\tns_to_timeval(time_usec * NSEC_PER_USEC);',b'vb->timestamp = time_usec * NSEC_PER_USEC;',1),(b'vbuf->timestamp = ns_to_timeval(0);',b'vb->timestamp = 0;',1),(b'timeval_to_ns(&vbuf->timestamp)',b'vb->timestamp',1)])
change('drivers/media/platform/msm/vidc/msm_vidc_common.h',[(b'V4L2_CTRL_ID2CLASS(idx)',b'V4L2_CTRL_ID2WHICH(idx)',1)])
for f in ['msm_vdec.c','msm_venc.c']:
    change('drivers/media/platform/msm/vidc/'+f,[(b'ctrl->ctrl_class',b'ctrl->which',1)])
change('include/media/videobuf2-core.h',[(b'\tvoid\t\t\t\t*alloc_ctx[VB2_MAX_PLANES];',b'\t/* Negotiated plane sizes for legacy vendor format negotiation. */\n\tunsigned int\t\t\tplane_sizes[VB2_MAX_PLANES];\n\tvoid\t\t\t\t*alloc_ctx[VB2_MAX_PLANES];',1)])
change('drivers/media/v4l2-core/videobuf2-core.c',[(b'\t*count = allocated_buffers;\n',b'\tmemcpy(q->plane_sizes, plane_sizes, sizeof(q->plane_sizes));\n\t*count = allocated_buffers;\n',2)])
change('net/bluetooth/l2cap_core.c',[(b'HCI_ROLE_SLAVE);',b'HCI_ROLE_SLAVE, NULL);',1)])
change('drivers/usb/gadget/configfs.c',[(b'usb_udc_attach_driver(name, &gi->composite.gadget_driver)',b'usb_gadget_probe_driver(&gi->composite.gadget_driver)',1)])
change('drivers/staging/android/ion/ion_cma_heap.c',[(b'dma_alloc_nonconsistent(dev, len,',b'dma_alloc_noncoherent(dev, len,',1),(b'\tif (info->is_cached)\n\t\treturn dma_mmap_nonconsistent(dev, vma, info->cpu_addr,\n\t\t\t\tinfo->handle, buffer->size);\n\telse',b'\tif (info->is_cached) {\n\t\tDEFINE_DMA_ATTRS(attrs);\n\n\t\tdma_set_attr(DMA_ATTR_NON_CONSISTENT, &attrs);\n\t\treturn dma_mmap_attrs(dev, vma, info->cpu_addr,\n\t\t\t\tinfo->handle, buffer->size, &attrs);\n\t} else',1)])
assert set(updates)==set(expected)
for name,(old,new) in updates.items():
    assert (digest(old),digest(new))==expected[name], name
for name,(old,new) in updates.items():
    (root/name).write_bytes(new)
    print('B45g repaired',name,digest(new))
