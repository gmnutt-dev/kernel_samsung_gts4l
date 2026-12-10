/* Copyright (c) 2015-2016, The Linux Foundation. All rights reserved.
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License version 2 and
 * only version 2 as published by the Free Software Foundation.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 */

#include <linux/kernel.h>
#include <linux/slab.h>
#include <linux/rbtree.h>
#include <linux/mutex.h>
#include <linux/err.h>
#include <linux/moduleparam.h>
#include <linux/atomic.h>
#include <asm/barrier.h>
#include <linux/msm_dma_iommu_mapping.h>

/*
 * A map has active callers and, optionally, one delayed-unmap cache hold.
 * The caller must hold a dma_buf reference while it owns an active map.
 * Serialize lookup, DMA operations and deletion under the same mutex so
 * neither an empty meta nor its backing scatterlist can disappear mid-call.
 */
struct msm_iommu_map {
	struct list_head lnode;
	struct device *dev;
	struct sg_table table;
	unsigned int nents;
	enum dma_data_direction dir;
	struct dma_attrs attrs;
	unsigned int users;
	bool cached;
	bool idle_accounted;
	u64 bytes;
};

struct msm_iommu_meta {
	struct rb_node node;
	struct list_head iommu_maps;
	void *buffer;
};

static struct rb_root iommu_root = RB_ROOT;
static DEFINE_MUTEX(msm_iommu_map_mutex);
static atomic64_t stage8b_maps = ATOMIC64_INIT(0);
static atomic64_t stage8b_unmaps = ATOMIC64_INIT(0);
static atomic64_t stage8b_reuses = ATOMIC64_INIT(0);
static atomic64_t stage8b_active = ATOMIC64_INIT(0);
static atomic64_t stage8b_final_active = ATOMIC64_INIT(0);
static atomic64_t stage8b_failed = ATOMIC64_INIT(0);

/* -1 preserves vendor delayed-unmap; 0 disables idle caching.
 * Positive values cap admission of new idle mappings, not active users.
 */
static int stage8g_max_idle = -1;
module_param_named(stage8g_max_idle, stage8g_max_idle, int, 0644);
static atomic64_t stage8g_idle_maps = ATOMIC64_INIT(0);
static atomic64_t stage8g_idle_bytes = ATOMIC64_INIT(0);
static atomic64_t stage8g_idle_bypasses = ATOMIC64_INIT(0);

static int stage8g_iommu_get(char *buf, const struct kernel_param *kp)
{
	return scnprintf(buf, PAGE_SIZE,
		"idle_maps=%lld idle_bytes=%lld idle_bypasses=%lld\n",
		(long long)atomic64_read(&stage8g_idle_maps),
		(long long)atomic64_read(&stage8g_idle_bytes),
		(long long)atomic64_read(&stage8g_idle_bypasses));
}
static const struct kernel_param_ops stage8g_iommu_ops = {
	.get = stage8g_iommu_get,
};
module_param_cb(stage8g_iommu_stats, &stage8g_iommu_ops, NULL, 0444);

/* All transitions are serialized by msm_iommu_map_mutex. */
static void stage8g_leave_idle(struct msm_iommu_map *map)
{
	if (!map->idle_accounted)
		return;
	map->idle_accounted = false;
	atomic64_dec(&stage8g_idle_maps);
	atomic64_sub(map->bytes, &stage8g_idle_bytes);
}

static int stage8b_iommu_get(char *buf, const struct kernel_param *kp)
{
	return scnprintf(buf, PAGE_SIZE,
		"maps=%lld unmaps=%lld reuses=%lld active_users=%lld final_active=%lld failed=%lld\n",
		(long long)atomic64_read(&stage8b_maps),
		(long long)atomic64_read(&stage8b_unmaps),
		(long long)atomic64_read(&stage8b_reuses),
		(long long)atomic64_read(&stage8b_active),
		(long long)atomic64_read(&stage8b_final_active),
		(long long)atomic64_read(&stage8b_failed));
}
static const struct kernel_param_ops stage8b_iommu_ops = {
	.get = stage8b_iommu_get,
};
module_param_cb(stage8b_iommu_stats, &stage8b_iommu_ops, NULL, 0444);

static struct msm_iommu_meta *msm_iommu_meta_lookup(void *buffer)
{
	struct rb_node *node = iommu_root.rb_node;
	struct msm_iommu_meta *meta;

	while (node) {
		meta = rb_entry(node, struct msm_iommu_meta, node);
		if (buffer < meta->buffer)
			node = node->rb_left;
		else if (buffer > meta->buffer)
			node = node->rb_right;
		else
			return meta;
	}
	return NULL;
}

static struct msm_iommu_meta *msm_iommu_meta_create(void *buffer)
{
	struct rb_node **link = &iommu_root.rb_node, *parent = NULL;
	struct msm_iommu_meta *meta, *entry;

	meta = kzalloc(sizeof(*meta), GFP_KERNEL);
	if (!meta)
		return NULL;
	meta->buffer = buffer;
	INIT_LIST_HEAD(&meta->iommu_maps);
	while (*link) {
		parent = *link;
		entry = rb_entry(parent, struct msm_iommu_meta, node);
		if (buffer < entry->buffer)
			link = &parent->rb_left;
		else
			link = &parent->rb_right;
	}
	rb_link_node(&meta->node, parent, link);
	rb_insert_color(&meta->node, &iommu_root);
	return meta;
}

static void msm_iommu_meta_reap(struct msm_iommu_meta *meta)
{
	if (list_empty(&meta->iommu_maps)) {
		rb_erase(&meta->node, &iommu_root);
		kfree(meta);
	}
}

static struct msm_iommu_map *msm_iommu_lookup(struct msm_iommu_meta *meta,
		struct device *dev)
{
	struct msm_iommu_map *map;

	list_for_each_entry(map, &meta->iommu_maps, lnode)
		if (map->dev == dev)
			return map;
	return NULL;
}

/* Own a complete scatterlist until the actual DMA unmap. */
static void msm_iommu_map_release(struct msm_iommu_map *map)
{
	stage8g_leave_idle(map);
	list_del(&map->lnode);
	dma_unmap_sg_attrs(map->dev, map->table.sgl, map->nents,
			map->dir, &map->attrs);
	sg_free_table(&map->table);
	atomic64_inc(&stage8b_unmaps);
	kfree(map);
}

/* Optional allocation-failure-driven eviction. Never run in a VM
 * shrinker: map/unmap already serialize DMA operations on this mutex.
 * Bound the number of records visited and maps released per failure.
 */
static unsigned int stage8h_evict_on_failure;
module_param_named(stage8h_evict_on_failure, stage8h_evict_on_failure, uint, 0644);
static atomic64_t stage8h_evicted_maps = ATOMIC64_INIT(0);
static atomic64_t stage8h_evicted_bytes = ATOMIC64_INIT(0);

static int stage8h_iommu_get(char *buf, const struct kernel_param *kp)
{
	return scnprintf(buf, PAGE_SIZE, "evicted_maps=%lld evicted_bytes=%lld\n",
		(long long)atomic64_read(&stage8h_evicted_maps),
		(long long)atomic64_read(&stage8h_evicted_bytes));
}
static const struct kernel_param_ops stage8h_iommu_ops = {
	.get = stage8h_iommu_get,
};
module_param_cb(stage8h_iommu_stats, &stage8h_iommu_ops, NULL, 0444);

static void stage8h_evict_idle(struct device *dev, unsigned int budget)
{
	struct rb_node *node, *next;
	struct msm_iommu_meta *meta;
	struct msm_iommu_map *map;
	unsigned int visited = 0;

	for (node = rb_first(&iommu_root); node && budget && visited < 256;
	     node = next, visited++) {
		next = rb_next(node);
		meta = rb_entry(node, struct msm_iommu_meta, node);
		map = msm_iommu_lookup(meta, dev);
		if (!map || map->users || !map->idle_accounted)
			continue;
		atomic64_inc(&stage8h_evicted_maps);
		atomic64_add(map->bytes, &stage8h_evicted_bytes);
		msm_iommu_map_release(map);
		msm_iommu_meta_reap(meta);
		budget--;
	}
}

static bool msm_iommu_map_matches(struct msm_iommu_map *map,
		struct scatterlist *sg, int nents, enum dma_data_direction dir,
		struct dma_attrs *attrs)
{
	struct scatterlist *src, *saved = map->table.sgl;
	int i;

	if (map->nents != nents || map->dir != dir)
		return false;
	for (i = 0; i < DMA_ATTR_MAX; i++) {
		if (i == DMA_ATTR_NO_DELAYED_UNMAP)
			continue;
		if (dma_get_attr(i, &map->attrs) != dma_get_attr(i, attrs))
			return false;
	}
	for_each_sg(sg, src, nents, i) {
		if (sg_page(src) != sg_page(saved) ||
		    src->offset != saved->offset || src->length != saved->length)
			return false;
		saved = sg_next(saved);
	}
	return true;
}

static void msm_iommu_copy_dma(struct msm_iommu_map *map,
		struct scatterlist *sg)
{
	struct scatterlist *dst, *saved = map->table.sgl;
	int i;

	for_each_sg(sg, dst, map->nents, i) {
		sg_dma_address(dst) = sg_dma_address(saved);
		sg_dma_len(dst) = sg_dma_len(saved);
		saved = sg_next(saved);
	}
}

int msm_dma_map_sg_attrs(struct device *dev, struct scatterlist *sg, int nents,
		enum dma_data_direction dir, struct dma_buf *dma_buf,
		struct dma_attrs *attrs)
{
	struct msm_iommu_meta *meta;
	struct msm_iommu_map *map;
	struct scatterlist *src, *dst;
	bool cached = !dma_get_attr(DMA_ATTR_NO_DELAYED_UNMAP, attrs);
	int ret, i;

	if (IS_ERR_OR_NULL(dev) || IS_ERR_OR_NULL(sg) ||
	    IS_ERR_OR_NULL(dma_buf) || nents <= 0)
		return -EINVAL;

	mutex_lock(&msm_iommu_map_mutex);
	meta = msm_iommu_meta_lookup(dma_buf->priv);
	if (!meta) {
		meta = msm_iommu_meta_create(dma_buf->priv);
		if (!meta) {
			ret = -ENOMEM;
			goto out;
		}
	}

	map = msm_iommu_lookup(meta, dev);
	if (map && !msm_iommu_map_matches(map, sg, nents, dir, attrs)) {
		/* A cached mapping may be replaced, an active one may not. */
		if (map->users) {
			ret = -EBUSY;
			goto out_reap;
		}
		msm_iommu_map_release(map);
		map = NULL;
	}
	if (map) {
		stage8g_leave_idle(map);
		map->users++;
		map->cached |= cached;
		msm_iommu_copy_dma(map, sg);
		if (is_device_dma_coherent(dev))
			dmb(ish);
		atomic64_inc(&stage8b_reuses);
		atomic64_inc(&stage8b_active);
		ret = nents;
		goto out;
	}

	map = kzalloc(sizeof(*map), GFP_KERNEL);
	if (!map) {
		ret = -ENOMEM;
		goto out_reap;
	}
	ret = sg_alloc_table(&map->table, nents, GFP_KERNEL);
	if (ret)
		goto out_free;
	map->nents = nents;
	map->dir = dir;
	map->dev = dev;
	if (attrs)
		map->attrs = *attrs;
	dst = map->table.sgl;
	for_each_sg(sg, src, nents, i) {
		sg_set_page(dst, sg_page(src), src->length, src->offset);
		map->bytes += src->length;
		dst = sg_next(dst);
	}

	ret = dma_map_sg_attrs(dev, map->table.sgl, nents, dir, &map->attrs);
	/* Preserve the vendor API's expectation of nents mapped entries. */
	if (ret != nents) {
		if (ret > 0)
			dma_unmap_sg_attrs(dev, map->table.sgl, nents, dir,
					&map->attrs);
		if (ret >= 0)
			ret = 0;
		goto out_table;
	}

	map->users = 1;
	map->cached = cached;
	list_add(&map->lnode, &meta->iommu_maps);
	msm_iommu_copy_dma(map, sg);
	atomic64_inc(&stage8b_maps);
	atomic64_inc(&stage8b_active);
	goto out;

out_table:
	sg_free_table(&map->table);
out_free:
	kfree(map);
out_reap:
	msm_iommu_meta_reap(meta);
out:
	if (ret <= 0) {
		unsigned int budget = min_t(unsigned int,
			READ_ONCE(stage8h_evict_on_failure), 32);
		atomic64_inc(&stage8b_failed);
		if (budget && (ret == -ENOMEM || ret == 0))
			stage8h_evict_idle(dev, budget);
	}
	mutex_unlock(&msm_iommu_map_mutex);
	return ret;
}
EXPORT_SYMBOL(msm_dma_map_sg_attrs);

void msm_dma_unmap_sg(struct device *dev, struct scatterlist *sgl, int nents,
		enum dma_data_direction dir, struct dma_buf *dma_buf)
{
	struct msm_iommu_meta *meta;
	struct msm_iommu_map *map;

	mutex_lock(&msm_iommu_map_mutex);
	meta = msm_iommu_meta_lookup(dma_buf->priv);
	map = meta ? msm_iommu_lookup(meta, dev) : NULL;
	if (WARN_ON(!map || !map->users))
		goto out;
	map->users--;
	atomic64_dec(&stage8b_active);
	if (!map->users) {
		int limit = READ_ONCE(stage8g_max_idle);

		if (!map->cached || (limit >= 0 &&
		    atomic64_read(&stage8g_idle_maps) >= limit)) {
			if (map->cached)
				atomic64_inc(&stage8g_idle_bypasses);
			msm_iommu_map_release(map);
		} else {
			map->idle_accounted = true;
			atomic64_inc(&stage8g_idle_maps);
			atomic64_add(map->bytes, &stage8g_idle_bytes);
		}
	}
	msm_iommu_meta_reap(meta);
out:
	mutex_unlock(&msm_iommu_map_mutex);
}
EXPORT_SYMBOL(msm_dma_unmap_sg);

int msm_dma_unmap_all_for_dev(struct device *dev)
{
	struct rb_node *node, *next;
	struct msm_iommu_meta *meta;
	struct msm_iommu_map *map;
	int ret = 0;

	mutex_lock(&msm_iommu_map_mutex);
	for (node = rb_first(&iommu_root); node; node = next) {
		next = rb_next(node);
		meta = rb_entry(node, struct msm_iommu_meta, node);
		map = msm_iommu_lookup(meta, dev);
		if (!map)
			continue;
		/* Discard cache ownership only; never steal an active user. */
		map->cached = false;
		if (map->users)
			ret = -EINVAL;
		else
			msm_iommu_map_release(map);
		msm_iommu_meta_reap(meta);
	}
	mutex_unlock(&msm_iommu_map_mutex);
	return ret;
}
EXPORT_SYMBOL(msm_dma_unmap_all_for_dev);

/*
 * ION calls this at final backing-buffer destruction, when no valid DMA
 * caller can still hold a reference. Remove all translations before those
 * pages can be reused. An active user here violates the caller contract;
 * count and warn rather than silently orphaning the mapping.
 */
void msm_dma_buf_freed(void *buffer)
{
	struct msm_iommu_meta *meta;
	struct msm_iommu_map *map, *next;

	mutex_lock(&msm_iommu_map_mutex);
	meta = msm_iommu_meta_lookup(buffer);
	if (!meta)
		goto out;
	list_for_each_entry_safe(map, next, &meta->iommu_maps, lnode) {
		if (WARN_ON(map->users)) {
			atomic64_add(map->users, &stage8b_final_active);
			atomic64_sub(map->users, &stage8b_active);
		}
		msm_iommu_map_release(map);
	}
	msm_iommu_meta_reap(meta);
out:
	mutex_unlock(&msm_iommu_map_mutex);
}
