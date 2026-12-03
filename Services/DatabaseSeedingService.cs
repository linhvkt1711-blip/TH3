using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Microsoft.EntityFrameworkCore;
using TH3.Models;

namespace TH3.Services
{
    public class DatabaseSeedingService
    {
        private readonly ApplicationDbContext _context;

        public DatabaseSeedingService(ApplicationDbContext context)
        {
            _context = context;
        }

        public async Task SeedClassifiedProductsAsync()
        {
            try
            {
                // 1. Đảm bảo database đã áp dụng migration
                await _context.Database.MigrateAsync();

                // 2. Đảm bảo danh mục "Ốp lưng" tồn tại
                var caseCategory = await _context.Categories
                    .FirstOrDefaultAsync(c => c.Name.Contains("Ốp") || c.Name.Contains("Case"));

                if (caseCategory == null)
                {
                    caseCategory = new Category
                    {
                        Name = "Ốp lưng"
                    };
                    _context.Categories.Add(caseCategory);
                    await _context.SaveChangesAsync();
                }

                // 3. Tự động tạo 4 dòng ốp lưng riêng biệt cho MỖI dòng điện thoại trong PhoneModel.DefaultPhones
                // (Trong suốt MagSafe, Silicone mịn, Da cao cấp, Sợi Carbon / Armor chống sốc)
                var allPhoneCases = new List<Product>();
                var siliconeImgPool = new[]
                {
                    "/images/cases/case_silicone_navy.png",
                    "/images/cases/case_silicone_mint.png",
                    "/images/cases/case_silicone_coral.png",
                    "/images/cases/case_silicone_obsidian.png",
                    "/images/cases/case_silicone_lavender.png"
                };
                var leatherImgPool = new[]
                {
                    "/images/cases/case_leather_caramel.png",
                    "/images/cases/case_leather_purple.png",
                    "/images/cases/case_leather_green.png",
                    "/images/cases/case_leather_brown.png"
                };

                for (int idx = 0; idx < PhoneModel.DefaultPhones.Count; idx++)
                {
                    var phone = PhoneModel.DefaultPhones[idx];
                    var code = phone.DeviceCode;
                    var phoneName = phone.Name;
                    var silImg = siliconeImgPool[idx % siliconeImgPool.Length];
                    var lthImg = leatherImgPool[idx % leatherImgPool.Length];
                    decimal basePrice = phone.Brand == "Xiaomi" ? 130000 : (170000 + idx * 15000);

                    allPhoneCases.Add(new Product
                    {
                        Name = $"Ốp Lưng {phoneName} MagSafe Trong Suốt Chống Ố (OL_{code}_CLR)",
                        Price = basePrice,
                        Description = $"Mã: OL_{code}_CLR | Tương thích riêng: {phoneName} ({code}). Nhựa TPU + PC trong suốt chống ố vàng, vòng nam châm MagSafe chuẩn xác, chỉ lắp vừa {phoneName}.",
                        ImageUrl = "/images/cases/case_clear_magsafe.png",
                        CaseTexturePath = "/images/cases/case_clear_magsafe.png",
                        MaterialType = "Clear",
                        CompatibleDeviceCode = code,
                        CategoryId = caseCategory.Id
                    });

                    allPhoneCases.Add(new Product
                    {
                        Name = $"Ốp Lưng {phoneName} Liquid Silicone Mịn Chống Bám Bẩn (OL_{code}_SIL)",
                        Price = basePrice + 40000,
                        Description = $"Mã: OL_{code}_SIL | Tương thích riêng: {phoneName} ({code}). Liquid Silicone phủ nano mịn màng, lót nỉ chống trầy lưng máy, khoét camera chuẩn {phoneName}.",
                        ImageUrl = silImg,
                        CaseTexturePath = silImg,
                        MaterialType = "Silicone",
                        CompatibleDeviceCode = code,
                        CategoryId = caseCategory.Id
                    });

                    allPhoneCases.Add(new Product
                    {
                        Name = $"Ốp Lưng {phoneName} Da Thuộc Cao Cấp Khâu Chỉ (OL_{code}_LTH)",
                        Price = basePrice + 110000,
                        Description = $"Mã: OL_{code}_LTH | Tương thích riêng: {phoneName} ({code}). Da thuộc sang trọng với đường chỉ khâu tinh tế, viền kim loại bảo vệ camera riêng của {phoneName}.",
                        ImageUrl = lthImg,
                        CaseTexturePath = lthImg,
                        MaterialType = "Leather",
                        CompatibleDeviceCode = code,
                        CategoryId = caseCategory.Id
                    });

                    allPhoneCases.Add(new Product
                    {
                        Name = $"Ốp Lưng {phoneName} Sợi Carbon Sport Chống Va Đập (OL_{code}_CRB)",
                        Price = basePrice + 140000,
                        Description = $"Mã: OL_{code}_CRB | Tương thích riêng: {phoneName} ({code}). Vân sợi Carbon 1500D siêu nhẹ kết hợp gờ chống sốc 4 góc, thiết kế chuẩn riêng cho {phoneName}.",
                        ImageUrl = idx % 2 == 0 ? "/images/cases/case_carbon_sport.png" : "/images/cases/case_armor_shockproof.png",
                        CaseTexturePath = idx % 2 == 0 ? "/images/cases/case_carbon_sport.png" : "/images/cases/case_armor_shockproof.png",
                        MaterialType = "Carbon",
                        CompatibleDeviceCode = code,
                        CategoryId = caseCategory.Id
                    });
                }

                // Cập nhật ảnh local cho các mẫu cũ nếu đang dùng link ngoài, và chèn đủ 4 mẫu/máy
                foreach (var sampleCase in allPhoneCases)
                {
                    var codeTag = sampleCase.Name.Split('(').Last().TrimEnd(')');
                    var existing = await _context.Products.FirstOrDefaultAsync(p =>
                        p.Name == sampleCase.Name
                        || (p.CompatibleDeviceCode == sampleCase.CompatibleDeviceCode && p.Name.Contains(codeTag)));

                    if (existing == null)
                    {
                        _context.Products.Add(sampleCase);
                    }
                    else if (string.IsNullOrWhiteSpace(existing.CaseTexturePath) || existing.ImageUrl?.StartsWith("http") == true)
                    {
                        existing.ImageUrl = sampleCase.ImageUrl;
                        existing.CaseTexturePath = sampleCase.CaseTexturePath;
                        existing.MaterialType = sampleCase.MaterialType;
                    }
                }

                await _context.SaveChangesAsync();
                await SeedPhoneCatalogAsync();
            }
            catch (Exception ex)
            {
                Console.WriteLine($"Seeding warning: {ex.Message}");
            }
        }

        public async Task SeedPhoneCatalogAsync()
        {
            var specs = new Dictionary<string, (double L, double W, double T, string CamJson)>
            {
                ["iphone-x"] = (143.6, 70.9, 7.7, "{\"x\":-24.06,\"y\":53.91,\"width\":10.62,\"height\":24.44}"),
                ["iphone-11"] = (150.9, 75.7, 8.3, "{\"x\":-19.64,\"y\":55.83,\"width\":24.78,\"height\":28.24}"),
                ["iphone-11-prm"] = (158.0, 77.8, 8.1, "{\"x\":-18.9,\"y\":58.7,\"width\":28.5,\"height\":28.5}"),
                ["iphone-12"] = (146.7, 71.5, 7.4, "{\"x\":-16.7,\"y\":53.0,\"width\":29.2,\"height\":32.2}"),
                ["iphone-12-prm"] = (160.8, 78.1, 7.4, "{\"x\":-20.1,\"y\":61.4,\"width\":28.5,\"height\":29.0}"),
                ["iphone-13"] = (146.7, 71.5, 7.65, "{\"x\":-17.6,\"y\":55.3,\"width\":30.5,\"height\":31.5}"),
                ["iphone-13-prm"] = (160.8, 78.1, 7.65, "{\"x\":-16.8,\"y\":57.2,\"width\":37.8,\"height\":39.8}"),
                ["iphone-14-prm"] = (160.7, 77.6, 7.85, "{\"x\":-15.5,\"y\":56.45,\"width\":37.0,\"height\":39.0}"),
                ["iphone-15-pro"] = (146.6, 70.6, 8.25, "{\"x\":-14.0,\"y\":51.5,\"width\":35.1,\"height\":36.6}"),
                ["iphone-15-pro-max"] = (159.9, 76.7, 8.25, "{\"x\":-15.7,\"y\":56.5,\"width\":38.0,\"height\":40.0}"),
                ["iphone-16-pro-max"] = (163.0, 77.6, 8.25, "{\"x\":-15.4,\"y\":57.7,\"width\":37.6,\"height\":39.2}"),
                ["iphone-17-prm"] = (163.4, 78.0, 8.75, "{\"x\":0.0,\"y\":57.9,\"width\":68.8,\"height\":39.2}"),
                ["iphone-18-prm"] = (163.0, 77.6, 8.25, "{\"x\":0.0,\"y\":57.5,\"width\":69.8,\"height\":41.0}"),
                ["redmi-note-10-pro"] = (164.0, 76.5, 8.1, "{\"x\":-21.0,\"y\":52.0,\"width\":28.0,\"height\":46.0}")
            };

            foreach (var p in PhoneModel.DefaultPhones)
            {
                var hasSpec = specs.TryGetValue(p.Slug, out var dim);
                var dimsJson = hasSpec
                    ? $"{{\"unit\":\"mm\",\"camera_cutout\":{dim.CamJson},\"buttons\":\"CalibratedGLB\",\"ports\":\"CalibratedGLB\",\"speakers\":\"CalibratedGLB\"}}"
                    : "{\"unit\":\"mm\",\"camera_cutout\":\"Unverified\",\"buttons\":\"Unverified\",\"ports\":\"Unverified\",\"speakers\":\"Unverified\"}";

                var existing = await _context.PhoneModels.FirstOrDefaultAsync(x => x.Slug == p.Slug);
                if (existing != null)
                {
                    if (hasSpec && (string.IsNullOrWhiteSpace(existing.DimensionsJson) || existing.DimensionsJson.Contains("Unverified") || existing.DimensionsJson != dimsJson))
                    {
                        existing.LengthMm = dim.L;
                        existing.WidthMm = dim.W;
                        existing.ThicknessMm = dim.T;
                        existing.DimensionsJson = dimsJson;
                        await _context.SaveChangesAsync();
                    }
                    continue;
                }

                var entity = new PhoneCatalogModel
                {
                    Brand = p.Brand,
                    Model = p.Name,
                    Variant = p.DeviceCode,
                    Slug = p.Slug,
                    DeviceCode = p.DeviceCode,
                    LengthMm = hasSpec ? dim.L : null,
                    WidthMm = hasSpec ? dim.W : null,
                    ThicknessMm = hasSpec ? dim.T : null,
                    DimensionsJson = dimsJson,
                    Status = !string.IsNullOrWhiteSpace(p.Model3DPath) ? "Verified" : "Draft"
                };
                _context.PhoneModels.Add(entity);
                await _context.SaveChangesAsync();

                if (!string.IsNullOrWhiteSpace(p.Model3DPath))
                {
                    _context.Phone3DAssets.Add(new Phone3DAsset
                    {
                        PhoneModelId = entity.Id,
                        FileUrl = p.Model3DPath,
                        OriginalFormat = p.Model3DPath.EndsWith(".gltf", StringComparison.OrdinalIgnoreCase) ? "GLTF" : "GLB",
                        CoordinateSystem = "Y-up,+Z-back",
                        Unit = "mm",
                        Verified = true
                    });
                    await _context.SaveChangesAsync();
                }
            }
        }
    }
}
