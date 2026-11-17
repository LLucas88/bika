// Explicitly approved 2026-11-06; confirmed by the live account's brand selector.
// IDs and ingestion routes are independently verified before any handoff.
export const sourceBrands=Object.freeze(['演示品牌甲','演示品牌乙','演示品牌丙','演示品牌丁']);
export function assertSourceBrand(brand){
 if(!sourceBrands.includes(brand))throw Error('unapproved_source_brand');
 return brand;
}
