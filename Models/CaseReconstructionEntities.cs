using System;
using System.Collections.Generic;
using System.ComponentModel.DataAnnotations;
using System.ComponentModel.DataAnnotations.Schema;

namespace TH3.Models
{
    [Table("PhoneModels")]
    public class PhoneCatalogModel
    {
        public int Id { get; set; }

        [Required, StringLength(60)]
        public string Brand { get; set; } = string.Empty;

        [Required, StringLength(100)]
        public string Model { get; set; } = string.Empty;

        [StringLength(100)]
        public string Variant { get; set; } = string.Empty;

        [Required, StringLength(100)]
        public string Slug { get; set; } = string.Empty;

        [StringLength(20)]
        public string DeviceCode { get; set; } = string.Empty;

        // Kích thước thực tính bằng millimeter (mm)
        public double? LengthMm { get; set; }
        public double? WidthMm { get; set; }
        public double? ThicknessMm { get; set; }

        // JSON lưu thông số cutout camera, nút bấm, cổng sạc, loa (đánh dấu Unverified nếu chưa xác minh)
        public string DimensionsJson { get; set; } = "{}";

        [StringLength(40)]
        public string Status { get; set; } = "Active";

        public DateTime CreatedAt { get; set; } = DateTime.UtcNow;

        public ICollection<Phone3DAsset> Assets { get; set; } = new List<Phone3DAsset>();
    }

    [Table("Phone3DAssets")]
    public class Phone3DAsset
    {
        public int Id { get; set; }

        public int PhoneModelId { get; set; }
        public PhoneCatalogModel? PhoneModel { get; set; }

        [Required, StringLength(500)]
        public string FileUrl { get; set; } = string.Empty;

        [StringLength(20)]
        public string OriginalFormat { get; set; } = "GLB";

        [StringLength(60)]
        public string CoordinateSystem { get; set; } = "Y-up,+Z-back";

        [StringLength(20)]
        public string Unit { get; set; } = "mm";

        public bool Verified { get; set; }

        public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
    }

    [Table("CaseProducts")]
    public class CaseProduct
    {
        public int Id { get; set; }

        // Liên kết tới bảng Products của cửa hàng khi Admin bấm Approve Product
        public int? ProductId { get; set; }
        public Product? StoreProduct { get; set; }

        [Required, StringLength(60)]
        public string SKU { get; set; } = string.Empty;

        [Required, StringLength(150)]
        public string Name { get; set; } = string.Empty;

        [StringLength(80)]
        public string Brand { get; set; } = string.Empty;

        // Silicone, TPU, PC, Leather, Hybrid, Other
        [StringLength(40)]
        public string CaseType { get; set; } = "Silicone";

        [StringLength(60)]
        public string Color { get; set; } = string.Empty;

        [StringLength(80)]
        public string Material { get; set; } = string.Empty;

        public string Description { get; set; } = string.Empty;

        [Column(TypeName = "decimal(18, 2)")]
        public decimal Price { get; set; }

        // Draft, Analyzing, NeedsReview, Approved, Rejected
        [StringLength(40)]
        public string Status { get; set; } = "Draft";

        // Thông tin điện thoại đang lắp ốp
        public int? TargetPhoneModelId { get; set; }
        public PhoneCatalogModel? TargetPhoneModel { get; set; }

        [StringLength(60)]
        public string TargetPhoneBrand { get; set; } = string.Empty;

        [StringLength(100)]
        public string TargetPhoneModelName { get; set; } = string.Empty;

        [StringLength(100)]
        public string TargetPhoneVariant { get; set; } = string.Empty;

        public bool ConfirmedSamePhoneModel { get; set; }

        // Thông tin kích thước tham chiếu (mm - không bắt buộc, thiếu => Unverified)
        public double? RefPhoneLengthMm { get; set; }
        public double? RefPhoneWidthMm { get; set; }
        public double? RefPhoneThicknessMm { get; set; }
        public double? RefCaseThicknessMm { get; set; }

        [StringLength(120)]
        public string? RefCameraCutoutSize { get; set; }

        [StringLength(250)]
        public string? RefButtonPositions { get; set; }

        [StringLength(250)]
        public string? RefPortPositions { get; set; }

        [StringLength(40)]
        public string ReferenceVerificationStatus { get; set; } = "Unverified";

        public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
        public DateTime UpdatedAt { get; set; } = DateTime.UtcNow;

        public ICollection<CaseImage> Images { get; set; } = new List<CaseImage>();
        public ICollection<Case3DAsset> Assets3D { get; set; } = new List<Case3DAsset>();
        public ICollection<ReconstructionJob> Jobs { get; set; } = new List<ReconstructionJob>();
        public ICollection<AlignmentResult> AlignmentResults { get; set; } = new List<AlignmentResult>();
        public ICollection<CompatibilityRecord> CompatibilityRecords { get; set; } = new List<CompatibilityRecord>();
    }

    [Table("CaseImages")]
    public class CaseImage
    {
        public int Id { get; set; }

        public int CaseProductId { get; set; }
        public CaseProduct? CaseProduct { get; set; }

        [Required, StringLength(500)]
        public string ImageUrl { get; set; } = string.Empty;

        // Rear, Front, Left, Right, Top, Bottom, Angled, CameraCloseUp, ButtonCloseUp, PortCloseUp
        [Required, StringLength(40)]
        public string ViewType { get; set; } = "Rear";

        public string? CameraIntrinsicsJson { get; set; }
        public string? CameraPoseJson { get; set; }
        public string? CameraMetadataJson { get; set; }

        public double? QualityScore { get; set; }

        [StringLength(40)]
        public string SegmentationStatus { get; set; } = "Pending";

        [StringLength(40)]
        public string ProcessingStatus { get; set; } = "Uploaded";

        [StringLength(500)]
        public string? CaseMaskUrl { get; set; }

        [StringLength(500)]
        public string? PhoneMaskUrl { get; set; }

        [StringLength(500)]
        public string? DepthMapUrl { get; set; }

        [StringLength(500)]
        public string? NocMapUrl { get; set; }

        public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
    }

    [Table("Case3DAssets")]
    public class Case3DAsset
    {
        public int Id { get; set; }

        public int CaseProductId { get; set; }
        public CaseProduct? CaseProduct { get; set; }

        // UploadedCase, UploadedCadTemplate, ReconstructedMesh, RetrievedCad
        [StringLength(50)]
        public string AssetKind { get; set; } = "UploadedCase";

        [Required, StringLength(500)]
        public string MeshUrl { get; set; } = string.Empty;

        [StringLength(500)]
        public string? TextureUrl { get; set; }

        public string? DimensionsJson { get; set; }

        [StringLength(80)]
        public string CanonicalOrientation { get; set; } = "Y-up,+Z-back";

        [StringLength(80)]
        public string ReconstructionMethod { get; set; } = "Pending";

        public double? Confidence { get; set; }

        [StringLength(250)]
        public string? SourceInfo { get; set; }

        [StringLength(60)]
        public string? TemplateGroup { get; set; }

        [StringLength(64)]
        public string? GeometrySignature { get; set; }

        [StringLength(500)]
        public string? GeometryMeshUrl { get; set; }

        public bool ReusedGeometry { get; set; }

        public string? AppearanceJson { get; set; }

        // Verified, Estimated, NeedsReview, InsufficientData
        [StringLength(40)]
        public string VerificationStatus { get; set; } = "NeedsReview";

        public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
    }

    [Table("CompatibilityRecords")]
    public class CompatibilityRecord
    {
        public int Id { get; set; }

        public int CaseProductId { get; set; }
        public CaseProduct? CaseProduct { get; set; }

        public int PhoneModelId { get; set; }
        public PhoneCatalogModel? PhoneModel { get; set; }

        [StringLength(40)]
        public string CompatibilityStatus { get; set; } = "NeedsReview";

        public double? FitScore { get; set; }

        public DateTime UpdatedAt { get; set; } = DateTime.UtcNow;
    }

    [Table("ReconstructionJobs")]
    public class ReconstructionJob
    {
        public int Id { get; set; }

        public int CaseProductId { get; set; }
        public CaseProduct? CaseProduct { get; set; }

        [StringLength(80)]
        public string? BackendJobId { get; set; }

        [StringLength(40)]
        public string JobType { get; set; } = "AnalyzeImages";

        // Queued, Running, Completed, NeedsReview, InsufficientData, Failed
        [StringLength(40)]
        public string Status { get; set; } = "Queued";

        public int Progress { get; set; }

        public string? ErrorMessage { get; set; }
        public string? ResultSummaryJson { get; set; }
        public string? LogsText { get; set; }

        public DateTime StartedAt { get; set; } = DateTime.UtcNow;
        public DateTime? CompletedAt { get; set; }
    }

    [Table("AlignmentResults")]
    public class AlignmentResult
    {
        public int Id { get; set; }

        public int CaseProductId { get; set; }
        public CaseProduct? CaseProduct { get; set; }

        public int PhoneModelId { get; set; }
        public PhoneCatalogModel? PhoneModel { get; set; }

        public int? Case3DAssetId { get; set; }
        public Case3DAsset? Case3DAsset { get; set; }

        public string RotationJson { get; set; } = "[[1,0,0],[0,1,0],[0,0,1]]";
        public string TranslationJson { get; set; } = "[0,0,0]";
        public string ScaleJson { get; set; } = "[1,1,1]";
        public string? RelativeTransformMatrixJson { get; set; }

        public double? AlignmentError { get; set; }
        public double? Confidence { get; set; }

        [StringLength(40)]
        public string Status { get; set; } = "NeedsReview";

        public DateTime CreatedAt { get; set; } = DateTime.UtcNow;

        public ICollection<FitValidationResult> FitValidations { get; set; } = new List<FitValidationResult>();
    }

    [Table("FitValidationResults")]
    public class FitValidationResult
    {
        public int Id { get; set; }

        public int AlignmentResultId { get; set; }
        public AlignmentResult? AlignmentResult { get; set; }

        public double FitScore { get; set; }
        public int CollisionCount { get; set; }
        public double? MaxPenetrationMm { get; set; }

        public string ClearanceReportJson { get; set; } = "{}";

        [StringLength(60)]
        public string CameraAlignment { get; set; } = "Unverified";

        [StringLength(60)]
        public string ButtonAlignment { get; set; } = "Unverified";

        [StringLength(60)]
        public string PortAlignment { get; set; } = "Unverified";

        public double GeometryConfidence { get; set; }

        // Verified, Needs Review, Insufficient Data, Rejected
        [StringLength(40)]
        public string FinalStatus { get; set; } = "Insufficient Data";

        public DateTime CreatedAt { get; set; } = DateTime.UtcNow;
    }
}

