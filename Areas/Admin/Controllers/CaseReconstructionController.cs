using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;
using TH3.Models;

namespace TH3.Areas.Admin.Controllers
{
    [Area("Admin")]
    [Authorize(Roles = "Admin")]
    public class CaseReconstructionController : Controller
    {
        private readonly ApplicationDbContext _db;
        private readonly IWebHostEnvironment _env;
        private readonly IHttpClientFactory _httpClientFactory;

        private static readonly string[] AllowedViewTypes =
        {
            "Rear", "Front", "Left", "Right", "Top", "Bottom",
            "Angled", "CameraCloseUp", "ButtonCloseUp", "PortCloseUp"
        };

        private static readonly string[] Allowed3DExtensions = { ".glb", ".gltf", ".obj", ".fbx", ".stl" };

        public CaseReconstructionController(
            ApplicationDbContext db,
            IWebHostEnvironment env,
            IHttpClientFactory httpClientFactory)
        {
            _db = db;
            _env = env;
            _httpClientFactory = httpClientFactory;
        }

        public async Task<IActionResult> Index()
        {
            var items = await _db.CaseProducts
                .Include(c => c.TargetPhoneModel)
                .Include(c => c.Images)
                .Include(c => c.Assets3D)
                .Include(c => c.AlignmentResults)
                    .ThenInclude(a => a.FitValidations)
                .OrderByDescending(c => c.UpdatedAt)
                .ToListAsync();

            return View(items);
        }

        public async Task<IActionResult> Editor(int? id)
        {
            var phoneModels = await _db.PhoneModels
                .Include(p => p.Assets)
                .OrderBy(p => p.Brand)
                .ThenBy(p => p.Model)
                .ToListAsync();

            CaseProduct model;
            if (id.HasValue && id.Value > 0)
            {
                model = await _db.CaseProducts
                    .Include(c => c.TargetPhoneModel)
                        .ThenInclude(p => p!.Assets)
                    .Include(c => c.Images)
                    .Include(c => c.Assets3D)
                    .Include(c => c.Jobs.OrderByDescending(j => j.StartedAt))
                    .Include(c => c.AlignmentResults.OrderByDescending(a => a.CreatedAt))
                        .ThenInclude(a => a.FitValidations.OrderByDescending(f => f.CreatedAt))
                    .FirstOrDefaultAsync(c => c.Id == id.Value) ?? new CaseProduct();
            }
            else
            {
                model = new CaseProduct
                {
                    SKU = $"CASE-{DateTime.UtcNow:yyyyMMddHHmm}",
                    CaseType = "Silicone",
                    Status = "Draft",
                    ReferenceVerificationStatus = "Unverified"
                };
            }

            ViewBag.PhoneModels = phoneModels;
            ViewBag.AllowedViewTypes = AllowedViewTypes;
            return View(model);
        }

        [HttpPost]
        public async Task<IActionResult> SaveProduct([FromBody] SaveCaseProductDto dto)
        {
            if (dto == null || string.IsNullOrWhiteSpace(dto.Name) || string.IsNullOrWhiteSpace(dto.SKU))
            {
                return BadRequest(new { success = false, message = "Tên sản phẩm và SKU là bắt buộc." });
            }

            CaseProduct entity;
            if (dto.Id > 0)
            {
                entity = await _db.CaseProducts.FirstOrDefaultAsync(c => c.Id == dto.Id)
                    ?? new CaseProduct();
                if (entity.Id == 0) _db.CaseProducts.Add(entity);
            }
            else
            {
                entity = new CaseProduct { CreatedAt = DateTime.UtcNow };
                _db.CaseProducts.Add(entity);
            }

            entity.Name = dto.Name.Trim();
            entity.SKU = dto.SKU.Trim();
            entity.Brand = dto.Brand?.Trim() ?? string.Empty;
            entity.CaseType = string.IsNullOrWhiteSpace(dto.CaseType) ? "Silicone" : dto.CaseType.Trim();
            entity.Color = dto.Color?.Trim() ?? string.Empty;
            entity.Material = dto.Material?.Trim() ?? entity.CaseType;
            entity.Description = dto.Description?.Trim() ?? string.Empty;
            entity.Price = dto.Price;
            entity.Status = string.IsNullOrWhiteSpace(dto.Status) ? "Draft" : dto.Status.Trim();

            entity.TargetPhoneModelId = dto.TargetPhoneModelId > 0 ? dto.TargetPhoneModelId : null;
            entity.TargetPhoneBrand = dto.TargetPhoneBrand?.Trim() ?? string.Empty;
            entity.TargetPhoneModelName = dto.TargetPhoneModelName?.Trim() ?? string.Empty;
            entity.TargetPhoneVariant = dto.TargetPhoneVariant?.Trim() ?? string.Empty;
            entity.ConfirmedSamePhoneModel = dto.ConfirmedSamePhoneModel;

            // Chỉ lưu số đo người dùng cung cấp; tuyệt đối không tự tạo số liệu giả
            entity.RefPhoneLengthMm = dto.RefPhoneLengthMm;
            entity.RefPhoneWidthMm = dto.RefPhoneWidthMm;
            entity.RefPhoneThicknessMm = dto.RefPhoneThicknessMm;
            entity.RefCaseThicknessMm = dto.RefCaseThicknessMm;
            entity.RefCameraCutoutSize = string.IsNullOrWhiteSpace(dto.RefCameraCutoutSize) ? null : dto.RefCameraCutoutSize.Trim();
            entity.RefButtonPositions = string.IsNullOrWhiteSpace(dto.RefButtonPositions) ? null : dto.RefButtonPositions.Trim();
            entity.RefPortPositions = string.IsNullOrWhiteSpace(dto.RefPortPositions) ? null : dto.RefPortPositions.Trim();

            int filledRefs = new object?[]
            {
                entity.RefPhoneLengthMm, entity.RefPhoneWidthMm, entity.RefPhoneThicknessMm,
                entity.RefCaseThicknessMm, entity.RefCameraCutoutSize, entity.RefButtonPositions, entity.RefPortPositions
            }.Count(v => v != null);

            entity.ReferenceVerificationStatus = filledRefs == 0
                ? "Unverified"
                : (filledRefs == 7 ? "Verified" : "PartiallyVerified");

            entity.UpdatedAt = DateTime.UtcNow;
            await _db.SaveChangesAsync();

            return Json(new
            {
                success = true,
                id = entity.Id,
                referenceVerificationStatus = entity.ReferenceVerificationStatus,
                message = "Đã lưu thông tin sản phẩm ốp."
            });
        }

        [HttpPost]
        public async Task<IActionResult> UploadImages(int caseProductId, List<IFormFile> files, List<string> viewTypes)
        {
            var caseProd = await _db.CaseProducts.FirstOrDefaultAsync(c => c.Id == caseProductId);
            if (caseProd == null)
                return NotFound(new { success = false, message = "Hãy bấm Save Product trước khi upload ảnh." });

            if (files == null || files.Count == 0)
                return BadRequest(new { success = false, message = "Chưa chọn file ảnh." });

            var folder = Path.Combine(_env.WebRootPath, "uploads", "cases", $"case_{caseProductId}", "images");
            Directory.CreateDirectory(folder);

            var added = new List<object>();
            for (int i = 0; i < files.Count; i++)
            {
                var file = files[i];
                if (file.Length == 0) continue;

                var viewType = (viewTypes != null && i < viewTypes.Count && AllowedViewTypes.Contains(viewTypes[i]))
                    ? viewTypes[i]
                    : "Rear";

                var ext = Path.GetExtension(file.FileName);
                var fileName = $"{Guid.NewGuid():N}{ext}";
                var savePath = Path.Combine(folder, fileName);
                using (var stream = new FileStream(savePath, FileMode.Create))
                {
                    await file.CopyToAsync(stream);
                }

                var imgEntity = new CaseImage
                {
                    CaseProductId = caseProductId,
                    ImageUrl = $"/uploads/cases/case_{caseProductId}/images/{fileName}",
                    ViewType = viewType,
                    SegmentationStatus = "Pending",
                    ProcessingStatus = "Uploaded"
                };
                _db.CaseImages.Add(imgEntity);
                await _db.SaveChangesAsync();

                added.Add(new
                {
                    id = imgEntity.Id,
                    imageUrl = imgEntity.ImageUrl,
                    viewType = imgEntity.ViewType,
                    segmentationStatus = imgEntity.SegmentationStatus,
                    processingStatus = imgEntity.ProcessingStatus
                });
            }

            return Json(new { success = true, images = added });
        }

        [HttpPost]
        public async Task<IActionResult> UpdateImageViewType(int imageId, string viewType)
        {
            var img = await _db.CaseImages.FirstOrDefaultAsync(i => i.Id == imageId);
            if (img == null) return NotFound();
            if (!AllowedViewTypes.Contains(viewType)) return BadRequest();

            img.ViewType = viewType;
            await _db.SaveChangesAsync();
            return Json(new { success = true });
        }

        [HttpPost]
        public async Task<IActionResult> ReplaceImage(int imageId, IFormFile file)
        {
            var img = await _db.CaseImages.FirstOrDefaultAsync(i => i.Id == imageId);
            if (img == null || file == null || file.Length == 0)
                return BadRequest(new { success = false, message = "Ảnh không hợp lệ." });

            var folder = Path.Combine(_env.WebRootPath, "uploads", "cases", $"case_{img.CaseProductId}", "images");
            Directory.CreateDirectory(folder);
            var fileName = $"{Guid.NewGuid():N}{Path.GetExtension(file.FileName)}";
            using (var stream = new FileStream(Path.Combine(folder, fileName), FileMode.Create))
            {
                await file.CopyToAsync(stream);
            }

            img.ImageUrl = $"/uploads/cases/case_{img.CaseProductId}/images/{fileName}";
            img.ProcessingStatus = "Uploaded";
            img.SegmentationStatus = "Pending";
            img.CaseMaskUrl = null;
            img.PhoneMaskUrl = null;
            img.DepthMapUrl = null;
            img.NocMapUrl = null;
            await _db.SaveChangesAsync();

            return Json(new { success = true, imageUrl = img.ImageUrl });
        }

        [HttpPost]
        public async Task<IActionResult> DeleteImage(int imageId)
        {
            var img = await _db.CaseImages.FirstOrDefaultAsync(i => i.Id == imageId);
            if (img == null) return NotFound();
            _db.CaseImages.Remove(img);
            await _db.SaveChangesAsync();
            return Json(new { success = true });
        }

        [HttpPost]
        public async Task<IActionResult> Upload3DModel(int caseProductId, string assetKind, IFormFile file, int? phoneModelId)
        {
            if (file == null || file.Length == 0)
                return BadRequest(new { success = false, message = "Chưa chọn file 3D." });

            var ext = Path.GetExtension(file.FileName).ToLowerInvariant();
            if (!Allowed3DExtensions.Contains(ext))
                return BadRequest(new { success = false, message = "Chỉ hỗ trợ GLB, GLTF, OBJ, FBX, STL." });

            var folder = Path.Combine(_env.WebRootPath, "uploads", "cases", $"case_{caseProductId}", "models");
            Directory.CreateDirectory(folder);
            var fileName = $"{assetKind}_{Guid.NewGuid():N}{ext}";
            var savedPath = Path.Combine(folder, fileName);
            using (var stream = new FileStream(savedPath, FileMode.Create))
            {
                await file.CopyToAsync(stream);
            }
            var publicUrl = $"/uploads/cases/case_{caseProductId}/models/{fileName}";

            // Chuẩn hóa sang GLB mm nếu không phải FBX (FBX cần loader phía client/export riêng)
            string finalUrl = publicUrl;
            string? dimensionsJson = null;
            if (ext != ".fbx")
            {
                try
                {
                    var normGlbPath = Path.Combine(folder, $"{assetKind}_{Guid.NewGuid():N}_norm.glb");
                    var client = _httpClientFactory.CreateClient();
                    client.Timeout = TimeSpan.FromSeconds(15);
                    var payload = JsonSerializer.Serialize(new
                    {
                        input_path = savedPath,
                        output_glb_path = normGlbPath,
                        unit_hint = "auto"
                    });
                    var resp = await client.PostAsync(
                        "http://localhost:5001/api/roca/normalize-mesh",
                        new StringContent(payload, Encoding.UTF8, "application/json"));
                    if (resp.IsSuccessStatusCode)
                    {
                        var normJson = await resp.Content.ReadAsStringAsync();
                        using var doc = JsonDocument.Parse(normJson);
                        if (doc.RootElement.TryGetProperty("dimensions_mm", out var dims))
                        {
                            dimensionsJson = dims.GetRawText();
                        }
                        finalUrl = $"/uploads/cases/case_{caseProductId}/models/{Path.GetFileName(normGlbPath)}";
                    }
                }
                catch
                {
                    // Giữ file gốc nếu AI service đang offline
                }
            }

            if (assetKind == "PhoneModel3D" && phoneModelId.HasValue && phoneModelId.Value > 0)
            {
                var pAsset = new Phone3DAsset
                {
                    PhoneModelId = phoneModelId.Value,
                    FileUrl = finalUrl,
                    OriginalFormat = ext.TrimStart('.').ToUpperInvariant(),
                    CoordinateSystem = "Y-up,+Z-back",
                    Unit = "mm",
                    Verified = false
                };
                _db.Phone3DAssets.Add(pAsset);
                await _db.SaveChangesAsync();
                return Json(new { success = true, fileUrl = finalUrl, assetKind });
            }

            var caseAsset = new Case3DAsset
            {
                CaseProductId = caseProductId,
                AssetKind = assetKind,
                MeshUrl = finalUrl,
                DimensionsJson = dimensionsJson,
                CanonicalOrientation = "Y-up,+Z-back",
                ReconstructionMethod = "AdminUploaded3D",
                Confidence = 1.0,
                SourceInfo = $"Uploaded ({file.FileName})",
                VerificationStatus = "Verified"
            };
            _db.Case3DAssets.Add(caseAsset);
            await _db.SaveChangesAsync();

            return Json(new { success = true, assetId = caseAsset.Id, fileUrl = finalUrl, dimensionsJson });
        }

        [HttpPost]
        public async Task<IActionResult> TriggerJob(int caseProductId, string jobType)
        {
            var caseProd = await _db.CaseProducts
                .Include(c => c.TargetPhoneModel)
                    .ThenInclude(p => p!.Assets)
                .Include(c => c.Images)
                .Include(c => c.Assets3D)
                .FirstOrDefaultAsync(c => c.Id == caseProductId);

            if (caseProd == null)
                return NotFound(new { success = false, message = "Không tìm thấy sản phẩm ốp." });

            if (caseProd.Images.Count == 0 && jobType is "AnalyzeImages" or "Recognition")
                return BadRequest(new { success = false, message = "Cần upload ít nhất 1 ảnh trước khi chạy." });

            var phone3dUrl = caseProd.TargetPhoneModel?.Assets.FirstOrDefault()?.FileUrl ?? string.Empty;
            var uploadedCaseUrl = caseProd.Assets3D
                .OrderByDescending(a => a.CreatedAt)
                .FirstOrDefault(a => a.AssetKind is "UploadedCase" or "UploadedCadTemplate")?.MeshUrl;

            var payload = new
            {
                case_product_id = caseProd.Id,
                sku = caseProd.SKU,
                name = caseProd.Name,
                case_type = caseProd.CaseType,
                color = caseProd.Color,
                material = caseProd.Material,
                job_type = jobType,
                images = caseProd.Images.Select(i => new
                {
                    image_id = i.Id,
                    file_url = i.ImageUrl,
                    local_path = Path.Combine(_env.WebRootPath, i.ImageUrl.TrimStart('/')),
                    view_type = i.ViewType
                }).ToList(),
                phone_target = new
                {
                    phone_model_id = caseProd.TargetPhoneModelId,
                    brand = caseProd.TargetPhoneModel?.Brand ?? caseProd.TargetPhoneBrand,
                    model = caseProd.TargetPhoneModel?.Model ?? caseProd.TargetPhoneModelName,
                    variant = caseProd.TargetPhoneModel?.Variant ?? caseProd.TargetPhoneVariant,
                    slug = caseProd.TargetPhoneModel?.Slug ?? "",
                    device_code = caseProd.TargetPhoneModel?.DeviceCode ?? "",
                    phone_3d_path = phone3dUrl,
                    confirmed_same_phone = caseProd.ConfirmedSamePhoneModel
                },
                reference_dimensions = new
                {
                    phone_length_mm = caseProd.RefPhoneLengthMm ?? caseProd.TargetPhoneModel?.LengthMm,
                    phone_width_mm = caseProd.RefPhoneWidthMm ?? caseProd.TargetPhoneModel?.WidthMm,
                    phone_thickness_mm = caseProd.RefPhoneThicknessMm ?? caseProd.TargetPhoneModel?.ThicknessMm,
                    case_thickness_mm = caseProd.RefCaseThicknessMm,
                    camera_cutout_size = caseProd.RefCameraCutoutSize,
                    button_positions = caseProd.RefButtonPositions,
                    port_positions = caseProd.RefPortPositions
                },
                uploaded_case_3d_path = uploadedCaseUrl,
                uploaded_phone_3d_path = phone3dUrl
            };

            try
            {
                var client = _httpClientFactory.CreateClient();
                client.Timeout = TimeSpan.FromSeconds(15);
                var resp = await client.PostAsync(
                    "http://localhost:5001/api/roca/jobs",
                    new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json"));

                if (!resp.IsSuccessStatusCode)
                    return StatusCode(503, new { success = false, message = "AI Service trả về lỗi khi tạo job." });

                var respBody = await resp.Content.ReadAsStringAsync();
                using var doc = JsonDocument.Parse(respBody);
                var backendJobId = doc.RootElement.GetProperty("job_id").GetString();

                var job = new ReconstructionJob
                {
                    CaseProductId = caseProd.Id,
                    BackendJobId = backendJobId,
                    JobType = jobType,
                    Status = "Queued",
                    Progress = 0,
                    StartedAt = DateTime.UtcNow
                };
                _db.ReconstructionJobs.Add(job);
                caseProd.Status = "Analyzing";
                await _db.SaveChangesAsync();

                return Json(new { success = true, jobId = job.Id, backendJobId });
            }
            catch (Exception ex)
            {
                return StatusCode(503, new { success = false, message = $"Không kết nối được AI Service cổng 5001: {ex.Message}" });
            }
        }

        [HttpGet]
        public async Task<IActionResult> PollJobStatus(int jobId)
        {
            var job = await _db.ReconstructionJobs.FirstOrDefaultAsync(j => j.Id == jobId);
            if (job == null) return NotFound();
            if (string.IsNullOrEmpty(job.BackendJobId)) return Json(job);

            try
            {
                var client = _httpClientFactory.CreateClient();
                var resp = await client.GetAsync($"http://localhost:5001/api/roca/jobs/{job.BackendJobId}");
                if (!resp.IsSuccessStatusCode)
                    return Json(new { success = false, status = job.Status, progress = job.Progress });

                var jsonStr = await resp.Content.ReadAsStringAsync();
                using var doc = JsonDocument.Parse(jsonStr);
                var root = doc.RootElement;

                var status = root.GetProperty("status").GetString() ?? job.Status;
                var progress = root.GetProperty("progress").GetInt32();
                var logsArr = root.TryGetProperty("logs", out var l) ? l.EnumerateArray().Select(x => x.GetString()).ToList() : new List<string?>();

                job.Status = status;
                job.Progress = progress;
                job.LogsText = string.Join("\n", logsArr);
                job.ErrorMessage = root.TryGetProperty("error_message", out var err) ? err.GetString() : null;

                if (status is "Completed" or "NeedsReview" or "InsufficientData" or "Failed"
                    && job.CompletedAt == null
                    && root.TryGetProperty("result", out var res)
                    && res.ValueKind == JsonValueKind.Object)
                {
                    job.CompletedAt = DateTime.UtcNow;
                    job.ResultSummaryJson = res.GetRawText();
                    await PersistJobResultsAsync(job.CaseProductId, res);
                }

                await _db.SaveChangesAsync();

                return Content(jsonStr, "application/json");
            }
            catch (Exception ex)
            {
                return Json(new { success = false, status = job.Status, progress = job.Progress, error = ex.Message });
            }
        }

        private async Task PersistJobResultsAsync(int caseProductId, JsonElement res)
        {
            var caseProd = await _db.CaseProducts
                .Include(c => c.Images)
                .FirstOrDefaultAsync(c => c.Id == caseProductId);
            if (caseProd == null) return;

            if (res.TryGetProperty("image_analyses", out var imgs) && imgs.ValueKind == JsonValueKind.Array)
            {
                foreach (var ia in imgs.EnumerateArray())
                {
                    var imgId = ia.GetProperty("image_id").GetInt32();
                    var entity = caseProd.Images.FirstOrDefault(i => i.Id == imgId);
                    if (entity == null) continue;

                    entity.QualityScore = ia.TryGetProperty("image_quality_score", out var q) && q.ValueKind == JsonValueKind.Number ? q.GetDouble() : null;
                    entity.SegmentationStatus = ia.TryGetProperty("segmentation_status", out var s) ? s.GetString() ?? "Pending" : entity.SegmentationStatus;
                    entity.ProcessingStatus = ia.TryGetProperty("processing_status", out var p) ? p.GetString() ?? "Processed" : entity.ProcessingStatus;
                    entity.CaseMaskUrl = ia.TryGetProperty("case_mask_url", out var cm) ? cm.GetString() : null;
                    entity.PhoneMaskUrl = ia.TryGetProperty("phone_mask_url", out var pm) ? pm.GetString() : null;
                    entity.DepthMapUrl = ia.TryGetProperty("depth_map_url", out var dm) ? dm.GetString() : null;
                    entity.NocMapUrl = ia.TryGetProperty("noc_map_url", out var nm) ? nm.GetString() : null;
                }
            }

            Case3DAsset? savedAsset = null;
            if (res.TryGetProperty("case_3d_asset", out var c3d) && c3d.ValueKind == JsonValueKind.Object)
            {
                var meshUrl = c3d.TryGetProperty("mesh_url", out var mu) ? mu.GetString() : null;
                if (!string.IsNullOrEmpty(meshUrl))
                {
                    var texUrl = c3d.TryGetProperty("texture_url", out var tu) ? tu.GetString() : null;
                    savedAsset = new Case3DAsset
                    {
                        CaseProductId = caseProductId,
                        AssetKind = c3d.TryGetProperty("verification_status", out var vs) && vs.GetString() == "Estimated"
                            ? "ReconstructedMesh"
                            : "SmartTemplateCad",
                        MeshUrl = meshUrl,
                        TextureUrl = !string.IsNullOrEmpty(texUrl) ? texUrl : caseProd.Images.FirstOrDefault(i => i.ViewType == "Rear")?.ImageUrl,
                        DimensionsJson = c3d.TryGetProperty("dimensions_mm", out var dm) ? dm.GetRawText() : null,
                        CanonicalOrientation = "Y-up,+Z-back",
                        ReconstructionMethod = c3d.TryGetProperty("reconstruction_method", out var rm) ? rm.GetString() ?? "ROCA" : "ROCA",
                        Confidence = 0.85,
                        TemplateGroup = c3d.TryGetProperty("template_group", out var tg) ? tg.GetString() : null,
                        GeometrySignature = c3d.TryGetProperty("geometry_signature", out var gs) ? gs.GetString() : null,
                        GeometryMeshUrl = c3d.TryGetProperty("geometry_mesh_url", out var gm) ? gm.GetString() : null,
                        ReusedGeometry = c3d.TryGetProperty("reused_geometry", out var rg) && rg.ValueKind == JsonValueKind.True,
                        AppearanceJson = c3d.TryGetProperty("appearance", out var ap) ? ap.GetRawText() : null,
                        VerificationStatus = c3d.TryGetProperty("verification_status", out var v2) ? v2.GetString() ?? "NeedsReview" : "NeedsReview"
                    };
                    _db.Case3DAssets.Add(savedAsset);
                    await _db.SaveChangesAsync();
                }
            }

            if (caseProd.TargetPhoneModelId.HasValue
                && res.TryGetProperty("alignment", out var align)
                && align.ValueKind == JsonValueKind.Object)
            {
                var alignEntity = new AlignmentResult
                {
                    CaseProductId = caseProductId,
                    PhoneModelId = caseProd.TargetPhoneModelId.Value,
                    Case3DAssetId = savedAsset?.Id,
                    RotationJson = align.TryGetProperty("rotation", out var r) ? r.GetRawText() : "[[1,0,0],[0,1,0],[0,0,1]]",
                    TranslationJson = align.TryGetProperty("translation", out var t) ? t.GetRawText() : "[0,0,0]",
                    ScaleJson = align.TryGetProperty("scale", out var sc) ? sc.GetRawText() : "[1,1,1]",
                    RelativeTransformMatrixJson = align.TryGetProperty("threejs_matrix", out var tm) ? tm.GetRawText() : null,
                    AlignmentError = align.TryGetProperty("alignment_error", out var ae) && ae.ValueKind == JsonValueKind.Number ? ae.GetDouble() : null,
                    Confidence = align.TryGetProperty("confidence", out var cf) && cf.ValueKind == JsonValueKind.Number ? cf.GetDouble() : 0.0,
                    Status = align.TryGetProperty("status", out var st) ? st.GetString() ?? "NeedsReview" : "NeedsReview"
                };
                _db.AlignmentResults.Add(alignEntity);
                await _db.SaveChangesAsync();

                if (res.TryGetProperty("fit_validation", out var fit) && fit.ValueKind == JsonValueKind.Object)
                {
                    var fitEntity = new FitValidationResult
                    {
                        AlignmentResultId = alignEntity.Id,
                        FitScore = fit.TryGetProperty("fit_score", out var fs) && fs.ValueKind == JsonValueKind.Number ? fs.GetDouble() : 0.0,
                        CollisionCount = fit.TryGetProperty("collision_count", out var cc) && cc.ValueKind == JsonValueKind.Number ? cc.GetInt32() : 0,
                        MaxPenetrationMm = fit.TryGetProperty("max_penetration_mm", out var mp) && mp.ValueKind == JsonValueKind.Number ? mp.GetDouble() : null,
                        ClearanceReportJson = fit.TryGetProperty("clearance_report", out var cr) ? cr.GetRawText() : "{}",
                        CameraAlignment = fit.TryGetProperty("camera_alignment", out var ca) ? ca.GetString() ?? "Unverified" : "Unverified",
                        ButtonAlignment = fit.TryGetProperty("button_alignment", out var ba) ? ba.GetString() ?? "Unverified" : "Unverified",
                        PortAlignment = fit.TryGetProperty("port_alignment", out var pa) ? pa.GetString() ?? "Unverified" : "Unverified",
                        GeometryConfidence = fit.TryGetProperty("geometry_confidence", out var gc) && gc.ValueKind == JsonValueKind.Number ? gc.GetDouble() : 0.0,
                        FinalStatus = fit.TryGetProperty("final_status", out var fstat) ? fstat.GetString() ?? "Insufficient Data" : "Insufficient Data"
                    };
                    _db.FitValidationResults.Add(fitEntity);

                    var compat = await _db.CompatibilityRecords.FirstOrDefaultAsync(x =>
                        x.CaseProductId == caseProductId && x.PhoneModelId == caseProd.TargetPhoneModelId.Value);
                    if (compat == null)
                    {
                        compat = new CompatibilityRecord
                        {
                            CaseProductId = caseProductId,
                            PhoneModelId = caseProd.TargetPhoneModelId.Value
                        };
                        _db.CompatibilityRecords.Add(compat);
                    }
                    compat.CompatibilityStatus = fitEntity.FinalStatus;
                    compat.FitScore = fitEntity.FitScore;
                    compat.UpdatedAt = DateTime.UtcNow;

                    caseProd.Status = fitEntity.FinalStatus == "Verified" ? "NeedsReview" : fitEntity.FinalStatus.Replace(" ", "");
                }
            }

            caseProd.UpdatedAt = DateTime.UtcNow;
            await _db.SaveChangesAsync();
        }

        [HttpPost]
        public async Task<IActionResult> ApproveProduct(int caseProductId)
        {
            var caseProd = await _db.CaseProducts
                .Include(c => c.TargetPhoneModel)
                .Include(c => c.Images)
                .Include(c => c.Assets3D)
                .FirstOrDefaultAsync(c => c.Id == caseProductId);

            if (caseProd == null) return NotFound(new { success = false, message = "Không tìm thấy sản phẩm." });

            var caseCat = await _db.Categories.FirstOrDefaultAsync(c => c.Name.Contains("Ốp") || c.Name.Contains("Case"));
            if (caseCat == null)
            {
                caseCat = new Category { Name = "Ốp lưng" };
                _db.Categories.Add(caseCat);
                await _db.SaveChangesAsync();
            }

            Product? storeProd = caseProd.ProductId.HasValue
                ? await _db.Products.FirstOrDefaultAsync(p => p.Id == caseProd.ProductId.Value)
                : null;

            if (storeProd == null)
            {
                storeProd = new Product();
                _db.Products.Add(storeProd);
            }

            var rearImg = caseProd.Images.FirstOrDefault(i => i.ViewType == "Rear")?.ImageUrl
                ?? caseProd.Images.FirstOrDefault()?.ImageUrl;
            var latest3D = caseProd.Assets3D.OrderByDescending(a => a.CreatedAt).FirstOrDefault();

            storeProd.Name = caseProd.Name;
            storeProd.Price = caseProd.Price;
            storeProd.Description = string.IsNullOrWhiteSpace(caseProd.Description)
                ? $"SKU: {caseProd.SKU} | Trạng thái 3D: {latest3D?.VerificationStatus ?? "Estimated"}"
                : caseProd.Description;
            storeProd.CategoryId = caseCat.Id;
            storeProd.CompatibleDeviceCode = caseProd.TargetPhoneModel?.DeviceCode ?? string.Empty;
            storeProd.MaterialType = !string.IsNullOrWhiteSpace(latest3D?.TemplateGroup)
                ? latest3D.TemplateGroup
                : caseProd.CaseType;
            storeProd.ImageUrl = rearImg ?? latest3D?.TextureUrl ?? storeProd.ImageUrl;
            storeProd.CaseTexturePath = latest3D?.TextureUrl ?? rearImg ?? storeProd.CaseTexturePath;
            storeProd.Case3DModelPath = latest3D?.MeshUrl ?? storeProd.Case3DModelPath;

            await _db.SaveChangesAsync();

            caseProd.ProductId = storeProd.Id;
            caseProd.Status = "Approved";
            caseProd.UpdatedAt = DateTime.UtcNow;
            await _db.SaveChangesAsync();

            return Json(new
            {
                success = true,
                storeProductId = storeProd.Id,
                verificationStatus = latest3D?.VerificationStatus ?? "Unverified",
                message = "Đã duyệt và đồng bộ sản phẩm lên cửa hàng & 3D Studio."
            });
        }
    }

    public class SaveCaseProductDto
    {
        public int Id { get; set; }
        public string Name { get; set; } = string.Empty;
        public string SKU { get; set; } = string.Empty;
        public string? Brand { get; set; }
        public string? CaseType { get; set; }
        public string? Color { get; set; }
        public string? Material { get; set; }
        public string? Description { get; set; }
        public decimal Price { get; set; }
        public string? Status { get; set; }
        public int? TargetPhoneModelId { get; set; }
        public string? TargetPhoneBrand { get; set; }
        public string? TargetPhoneModelName { get; set; }
        public string? TargetPhoneVariant { get; set; }
        public bool ConfirmedSamePhoneModel { get; set; }
        public double? RefPhoneLengthMm { get; set; }
        public double? RefPhoneWidthMm { get; set; }
        public double? RefPhoneThicknessMm { get; set; }
        public double? RefCaseThicknessMm { get; set; }
        public string? RefCameraCutoutSize { get; set; }
        public string? RefButtonPositions { get; set; }
        public string? RefPortPositions { get; set; }
    }
}

