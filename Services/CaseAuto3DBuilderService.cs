using System;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;
using TH3.Models;

namespace TH3.Services
{
    /// <summary>
    /// Shared Zero-Retrain AI 3D case builder invoked automatically whenever a case product
    /// is added or updated via either /Product or /Admin/Product.
    /// </summary>
    public class CaseAuto3DBuilderService
    {
        private readonly IHttpClientFactory _httpClientFactory;
        private readonly IProductRepository _productRepository;

        public CaseAuto3DBuilderService(
            IHttpClientFactory httpClientFactory,
            IProductRepository productRepository)
        {
            _httpClientFactory = httpClientFactory;
            _productRepository = productRepository;
        }

        public static bool IsCaseProduct(Product product, string? categoryName)
        {
            var cat = categoryName ?? string.Empty;
            var name = product.Name ?? string.Empty;
            return cat.Contains("ốp", StringComparison.OrdinalIgnoreCase)
                || cat.Contains("case", StringComparison.OrdinalIgnoreCase)
                || name.Contains("ốp", StringComparison.OrdinalIgnoreCase)
                || name.Contains("case", StringComparison.OrdinalIgnoreCase)
                || !string.IsNullOrWhiteSpace(product.CompatibleDeviceCode);
        }

        public async Task SyncAndBuild3DAsync(Product product, bool allowUpdateMaterial)
        {
            if (product.Id <= 0 || string.IsNullOrWhiteSpace(product.ImageUrl)) return;

            // Always sync CaseTexturePath immediately so Studio never keeps stale textures
            product.CaseTexturePath = product.ImageUrl;
            await _productRepository.UpdateAsync(product);

            try
            {
                var client = _httpClientFactory.CreateClient();
                client.Timeout = TimeSpan.FromSeconds(15);
                var payload = new
                {
                    product_id = product.Id,
                    image_path = product.ImageUrl,
                    name = product.Name ?? string.Empty,
                    case_type_hint = product.MaterialType ?? string.Empty,
                    device_code = product.CompatibleDeviceCode ?? string.Empty,
                    phone_slug = string.Empty
                };
                var resp = await client.PostAsync(
                    "http://localhost:5001/api/roca/auto-build-product-3d",
                    new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json"));

                if (!resp.IsSuccessStatusCode) return;
                var json = await resp.Content.ReadAsStringAsync();
                using var doc = JsonDocument.Parse(json);
                var root = doc.RootElement;
                if (!root.TryGetProperty("success", out var okProp) || !okProp.GetBoolean()) return;

                if (root.TryGetProperty("texture_url", out var texProp) && !string.IsNullOrWhiteSpace(texProp.GetString()))
                    product.CaseTexturePath = texProp.GetString();
                if (root.TryGetProperty("mesh_url", out var meshProp) && !string.IsNullOrWhiteSpace(meshProp.GetString()))
                    product.Case3DModelPath = meshProp.GetString();
                if (allowUpdateMaterial && root.TryGetProperty("template_group", out var grpProp))
                {
                    var grp = grpProp.GetString();
                    if (!string.IsNullOrWhiteSpace(grp))
                    {
                        product.MaterialType = grp switch
                        {
                            "ClearTPU" => "Clear",
                            "ShockproofArmor" => "ShockproofArmor",
                            "Leather" => "Leather",
                            "Silicone" => "Silicone",
                            _ => product.MaterialType
                        };
                    }
                }
                await _productRepository.UpdateAsync(product);
            }
            catch
            {
                // Safe fallback: CaseTexturePath already updated to product.ImageUrl
            }
        }
    }
}

