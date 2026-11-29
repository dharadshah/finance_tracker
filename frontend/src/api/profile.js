import client from './client'

// Category targets inside Indian equity, with current share and gap per bucket
export async function getCategoryTargets(owner) {
  const res = await client.get(`/profile/${encodeURIComponent(owner)}/category-targets`)
  return res.data
}

// targets: { bucket: pct } for all buckets, adding up to 100
export async function saveCategoryTargets(owner, targets) {
  const res = await client.put(`/profile/${encodeURIComponent(owner)}/category-targets`, { targets })
  return res.data
}
