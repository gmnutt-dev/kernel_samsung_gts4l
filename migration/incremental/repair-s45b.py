#!/usr/bin/env python3
"""Migrate six vendor queue_setup implementations to the actual VB2 ABI."""
import pathlib, re, hashlib, sys
root=pathlib.Path(sys.argv[1])
prefix='drivers/media/platform/msm/'
plan=[
 ('camera_v2/fd/msm_fd_dev.c','974696c18a64fa9ab53b38a3fec39e5ccfceff06','09bb659ae772f90e5f5de9423a002d7d8e716df9'),
 ('camera_v2/jpeg_dma/msm_jpeg_dma_dev.c','4b4846907d0f4a570ae423761777812759e8e187','46086d0ad0ef1ed884c08f74dd8b9f7c27938814'),
 ('camera_v2/msm_vb2/msm_vb2.c','d3a1e9c52aa36beac593c06660fec8d500ebd56a','4e62f5618d3961aa702998ed49ead6d754db32a4'),
 ('sde/rotator/sde_rotator_dev.c','b0429808bfc7c3b078f1f589a0cb1c6e31cae33b','aed43ae3d7c6f835fc82fced5b3b49fddcc01d79'),
 ('vidc/msm_vdec.c','5ad396cbfe326cd2894739ba75a18561fa9808c7','7d8899972b77d408147a83b262b9ad76bea60490'),
 ('vidc/msm_venc.c','cb0965e4254687c2b00c98e2104d2f151298a08c','7d21fcddbbec8d07678663d04f0c8aecc8ad2337'),
]
def blob(b): return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
updates={}
for f,before,after in plan:
    p=root/(prefix+f)
    raw=p.read_bytes()
    assert blob(raw)==before, (f,'input')
    text=raw.decode()
    m=re.search(r'^static int \w+_queue_setup\(.*?^}',text,re.M|re.S)
    assert m, f
    old=m.group()
    new=re.sub(r'^\s*const void \*parg,\n','',old,count=1,flags=re.M)
    assert new!=old
    if f.endswith('msm_fd_dev.c'):
        new=new.replace('const struct v4l2_format *fmt = parg;','unsigned int size = ctx->format.sizeimage;').replace('''\t*num_planes = 1;

\tif (NULL == fmt)
\t\tsizes[0] = ctx->format.sizeimage;
\telse
\t\tsizes[0] = fmt->fmt.pix.sizeimage;''','''\tif (*num_planes) {
\t\tif (*num_planes != 1 || sizes[0] < size)
\t\t\treturn -EINVAL;
\t} else {
\t\t*num_planes = 1;
\t\tsizes[0] = size;
\t}''')
    elif f.endswith('msm_jpeg_dma_dev.c'):
        new=new.replace('struct v4l2_format *fmt = (struct v4l2_format *)parg;','unsigned int size;')
        a=new.index('\tif (NULL == fmt)')
        b=new.index('\talloc_ctxs[0]',a)
        new=new[:a]+'''\tswitch (q->type) {
\tcase V4L2_BUF_TYPE_VIDEO_OUTPUT:
\t\tsize = ctx->format_out.fmt.pix.sizeimage;
\t\tbreak;
\tcase V4L2_BUF_TYPE_VIDEO_CAPTURE:
\t\tsize = ctx->format_cap.fmt.pix.sizeimage;
\t\tbreak;
\tdefault:
\t\treturn -EINVAL;
\t}

\tif (*num_planes) {
\t\tif (*num_planes != 1 || sizes[0] < size)
\t\t\treturn -EINVAL;
\t} else {
\t\t*num_planes = 1;
\t\tsizes[0] = size;
\t}
'''+new[b:]
    elif f.endswith('msm_vb2.c'):
        new=new.replace('data->num_planes > VIDEO_MAX_PLANES','!data->num_planes || data->num_planes > VIDEO_MAX_PLANES').replace('''\t\t*num_planes = data->num_planes;

\t\tfor (i = 0; i < data->num_planes; i++)
\t\t\tsizes[i] = data->plane_sizes[i];''','''\t\tif (*num_planes) {
\t\t\tif (*num_planes != data->num_planes)
\t\t\t\treturn -EINVAL;
\t\t\tfor (i = 0; i < data->num_planes; i++)
\t\t\t\tif (sizes[i] < data->plane_sizes[i])
\t\t\t\t\treturn -EINVAL;
\t\t} else {
\t\t\t*num_planes = data->num_planes;
\t\t\tfor (i = 0; i < data->num_planes; i++)
\t\t\t\tsizes[i] = data->plane_sizes[i];
\t\t}''')
    elif f.endswith('sde_rotator_dev.c'):
        new=new.replace('\tconst struct v4l2_format *fmt = parg;\n','')
        a=new.index('\tif (NULL == fmt)')
        b=new.index('\t*num_planes = 1;',a)
        new=new[:a]+'''\t/* Incremental allocation would destroy existing buffer metadata. */
\tif (*num_planes)
\t\treturn -EINVAL;

\tswitch (q->type) {
\tcase V4L2_BUF_TYPE_VIDEO_OUTPUT:
\t\tsizes[0] = ctx->format_out.fmt.pix.sizeimage;
\t\tbreak;
\tcase V4L2_BUF_TYPE_VIDEO_CAPTURE:
\t\tsizes[0] = ctx->format_cap.fmt.pix.sizeimage;
\t\tbreak;
\tdefault:
\t\treturn -EINVAL;
\t}

'''+new[b:]
    else:
        a=new.index('\tinst = q->drv_priv;')
        new=new[:a]+'''\t/* Firmware count negotiation assumes a complete REQBUFS allocation. */
\tif (!num_planes || *num_planes)
\t\treturn -EINVAL;

'''+new[a:]
    assert 'parg' not in new and new!=old
    edits=[[old,new]]
    for doc in [' * @fmt: Pointer to v4l2 format struct (NULL is valid argument).\n',' * @parg: Pointer to v4l2 format struct (NULL is valid argument).\n']:
        if doc in text:
            assert text.count(doc)==1
            edits.append([doc,''])
    result=text
    for a,b in edits:
        assert result.count(a)==1
        result=result.replace(a,b)
    assert blob(result.encode())==after, (f,'output',blob(result.encode()))
    updates[p]=result.encode()
for p,data in updates.items():
    p.write_bytes(data)
    print('S45b repaired',p.relative_to(root),blob(data))
