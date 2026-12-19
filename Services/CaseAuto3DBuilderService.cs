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

        public static bool HasCurrentTexture(Product product)
        {
            return product.CaseTexturePath?.EndsWith(
                "/appearance_texture_v2.png",
                StringComparison.OrdinalIgnoreCase) == true;
        }

        public async Task SyncAndBuild3DAsync(Product product, bool allowUpdateMaterial)
        {
            if (product.Id <= 0)
                throw new InvalidOperationException("Lưu sản phẩm trước khi dựng texture ROCA.");
            if (string.IsNullOrWhiteSpace(product.ImageUrl))
                throw new InvalidOperationException("Sản phẩm ốp cần có ảnh chính để dựng texture ROCA.");

            var client = _httpClientFactory.CreateClient();
            client.Timeout = TimeSpan.FromMinutes(2);
            var payload = new
            {
                product_id = product.Id,
                image_path = product.ImageUrl,
                name = product.Name ?? string.Empty,
                case_type_hint = product.MaterialType ?? string.Empty,
                device_code = product.CompatibleDeviceCode ?? string.Empty,
                phone_slug = string.Empty
            };
            using var response = await client.PostAsync(
                "http://localhost:5001/api/roca/auto-build-product-3d",
                new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json"));
            var json = await response.Content.ReadAsStringAsync();
            if (!response.IsSuccessStatusCode)
                throw new HttpRequestException($"ROCA texture generation failed ({(int)response.StatusCode}): {json}");

            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;
            if (!root.TryGetProperty("success", out var okProp) || !okProp.GetBoolean())
                throw new InvalidOperationException($"ROCA texture generation was not successful: {json}");
            var textureUrl = root.TryGetProperty("texture_url", out var texProp)
                ? texProp.GetString()
                : null;
            if (textureUrl == null
                || !textureUrl.EndsWith("/appearance_texture_v2.png", StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException($"ROCA returned no current texture: {json}");

            product.CaseTexturePath = textureUrl;
            var meshUrl = root.TryGetProperty("mesh_url", out var meshProp)
                ? meshProp.GetString()
                : null;
            if (meshUrl is not null && meshUrl.Length > 0)
                product.Case3DModelPath = meshUrl;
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
    }
}

