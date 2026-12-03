using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace TH3.Migrations
{
    /// <inheritdoc />
    public partial class AddCaseReconstructionPipeline : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.CreateTable(
                name: "PhoneModels",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    Brand = table.Column<string>(type: "nvarchar(60)", maxLength: 60, nullable: false),
                    Model = table.Column<string>(type: "nvarchar(100)", maxLength: 100, nullable: false),
                    Variant = table.Column<string>(type: "nvarchar(100)", maxLength: 100, nullable: false),
                    Slug = table.Column<string>(type: "nvarchar(100)", maxLength: 100, nullable: false),
                    DeviceCode = table.Column<string>(type: "nvarchar(20)", maxLength: 20, nullable: false),
                    LengthMm = table.Column<double>(type: "float", nullable: true),
                    WidthMm = table.Column<double>(type: "float", nullable: true),
                    ThicknessMm = table.Column<double>(type: "float", nullable: true),
                    DimensionsJson = table.Column<string>(type: "nvarchar(max)", nullable: false),
                    Status = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_PhoneModels", x => x.Id);
                });

            migrationBuilder.CreateTable(
                name: "CaseProducts",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    ProductId = table.Column<int>(type: "int", nullable: true),
                    SKU = table.Column<string>(type: "nvarchar(60)", maxLength: 60, nullable: false),
                    Name = table.Column<string>(type: "nvarchar(150)", maxLength: 150, nullable: false),
                    Brand = table.Column<string>(type: "nvarchar(80)", maxLength: 80, nullable: false),
                    CaseType = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    Color = table.Column<string>(type: "nvarchar(60)", maxLength: 60, nullable: false),
                    Material = table.Column<string>(type: "nvarchar(80)", maxLength: 80, nullable: false),
                    Description = table.Column<string>(type: "nvarchar(max)", nullable: false),
                    Price = table.Column<decimal>(type: "decimal(18,2)", nullable: false),
                    Status = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    TargetPhoneModelId = table.Column<int>(type: "int", nullable: true),
                    TargetPhoneBrand = table.Column<string>(type: "nvarchar(60)", maxLength: 60, nullable: false),
                    TargetPhoneModelName = table.Column<string>(type: "nvarchar(100)", maxLength: 100, nullable: false),
                    TargetPhoneVariant = table.Column<string>(type: "nvarchar(100)", maxLength: 100, nullable: false),
                    ConfirmedSamePhoneModel = table.Column<bool>(type: "bit", nullable: false),
                    RefPhoneLengthMm = table.Column<double>(type: "float", nullable: true),
                    RefPhoneWidthMm = table.Column<double>(type: "float", nullable: true),
                    RefPhoneThicknessMm = table.Column<double>(type: "float", nullable: true),
                    RefCaseThicknessMm = table.Column<double>(type: "float", nullable: true),
                    RefCameraCutoutSize = table.Column<string>(type: "nvarchar(120)", maxLength: 120, nullable: true),
                    RefButtonPositions = table.Column<string>(type: "nvarchar(250)", maxLength: 250, nullable: true),
                    RefPortPositions = table.Column<string>(type: "nvarchar(250)", maxLength: 250, nullable: true),
                    ReferenceVerificationStatus = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false),
                    UpdatedAt = table.Column<DateTime>(type: "datetime2", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_CaseProducts", x => x.Id);
                    table.ForeignKey(
                        name: "FK_CaseProducts_PhoneModels_TargetPhoneModelId",
                        column: x => x.TargetPhoneModelId,
                        principalTable: "PhoneModels",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                    table.ForeignKey(
                        name: "FK_CaseProducts_Products_ProductId",
                        column: x => x.ProductId,
                        principalTable: "Products",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.SetNull);
                });

            migrationBuilder.CreateTable(
                name: "Phone3DAssets",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    PhoneModelId = table.Column<int>(type: "int", nullable: false),
                    FileUrl = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: false),
                    OriginalFormat = table.Column<string>(type: "nvarchar(20)", maxLength: 20, nullable: false),
                    CoordinateSystem = table.Column<string>(type: "nvarchar(60)", maxLength: 60, nullable: false),
                    Unit = table.Column<string>(type: "nvarchar(20)", maxLength: 20, nullable: false),
                    Verified = table.Column<bool>(type: "bit", nullable: false),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_Phone3DAssets", x => x.Id);
                    table.ForeignKey(
                        name: "FK_Phone3DAssets_PhoneModels_PhoneModelId",
                        column: x => x.PhoneModelId,
                        principalTable: "PhoneModels",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateTable(
                name: "Case3DAssets",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    CaseProductId = table.Column<int>(type: "int", nullable: false),
                    AssetKind = table.Column<string>(type: "nvarchar(50)", maxLength: 50, nullable: false),
                    MeshUrl = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: false),
                    TextureUrl = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: true),
                    DimensionsJson = table.Column<string>(type: "nvarchar(max)", nullable: true),
                    CanonicalOrientation = table.Column<string>(type: "nvarchar(80)", maxLength: 80, nullable: false),
                    ReconstructionMethod = table.Column<string>(type: "nvarchar(80)", maxLength: 80, nullable: false),
                    Confidence = table.Column<double>(type: "float", nullable: true),
                    SourceInfo = table.Column<string>(type: "nvarchar(250)", maxLength: 250, nullable: true),
                    VerificationStatus = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_Case3DAssets", x => x.Id);
                    table.ForeignKey(
                        name: "FK_Case3DAssets_CaseProducts_CaseProductId",
                        column: x => x.CaseProductId,
                        principalTable: "CaseProducts",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateTable(
                name: "CaseImages",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    CaseProductId = table.Column<int>(type: "int", nullable: false),
                    ImageUrl = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: false),
                    ViewType = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    CameraIntrinsicsJson = table.Column<string>(type: "nvarchar(max)", nullable: true),
                    CameraPoseJson = table.Column<string>(type: "nvarchar(max)", nullable: true),
                    CameraMetadataJson = table.Column<string>(type: "nvarchar(max)", nullable: true),
                    QualityScore = table.Column<double>(type: "float", nullable: true),
                    SegmentationStatus = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    ProcessingStatus = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    CaseMaskUrl = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: true),
                    PhoneMaskUrl = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: true),
                    DepthMapUrl = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: true),
                    NocMapUrl = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: true),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_CaseImages", x => x.Id);
                    table.ForeignKey(
                        name: "FK_CaseImages_CaseProducts_CaseProductId",
                        column: x => x.CaseProductId,
                        principalTable: "CaseProducts",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateTable(
                name: "CompatibilityRecords",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    CaseProductId = table.Column<int>(type: "int", nullable: false),
                    PhoneModelId = table.Column<int>(type: "int", nullable: false),
                    CompatibilityStatus = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    FitScore = table.Column<double>(type: "float", nullable: true),
                    UpdatedAt = table.Column<DateTime>(type: "datetime2", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_CompatibilityRecords", x => x.Id);
                    table.ForeignKey(
                        name: "FK_CompatibilityRecords_CaseProducts_CaseProductId",
                        column: x => x.CaseProductId,
                        principalTable: "CaseProducts",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                    table.ForeignKey(
                        name: "FK_CompatibilityRecords_PhoneModels_PhoneModelId",
                        column: x => x.PhoneModelId,
                        principalTable: "PhoneModels",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "ReconstructionJobs",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    CaseProductId = table.Column<int>(type: "int", nullable: false),
                    BackendJobId = table.Column<string>(type: "nvarchar(80)", maxLength: 80, nullable: true),
                    JobType = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    Status = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    Progress = table.Column<int>(type: "int", nullable: false),
                    ErrorMessage = table.Column<string>(type: "nvarchar(max)", nullable: true),
                    ResultSummaryJson = table.Column<string>(type: "nvarchar(max)", nullable: true),
                    LogsText = table.Column<string>(type: "nvarchar(max)", nullable: true),
                    StartedAt = table.Column<DateTime>(type: "datetime2", nullable: false),
                    CompletedAt = table.Column<DateTime>(type: "datetime2", nullable: true)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_ReconstructionJobs", x => x.Id);
                    table.ForeignKey(
                        name: "FK_ReconstructionJobs_CaseProducts_CaseProductId",
                        column: x => x.CaseProductId,
                        principalTable: "CaseProducts",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateTable(
                name: "AlignmentResults",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    CaseProductId = table.Column<int>(type: "int", nullable: false),
                    PhoneModelId = table.Column<int>(type: "int", nullable: false),
                    Case3DAssetId = table.Column<int>(type: "int", nullable: true),
                    RotationJson = table.Column<string>(type: "nvarchar(max)", nullable: false),
                    TranslationJson = table.Column<string>(type: "nvarchar(max)", nullable: false),
                    ScaleJson = table.Column<string>(type: "nvarchar(max)", nullable: false),
                    RelativeTransformMatrixJson = table.Column<string>(type: "nvarchar(max)", nullable: true),
                    AlignmentError = table.Column<double>(type: "float", nullable: true),
                    Confidence = table.Column<double>(type: "float", nullable: true),
                    Status = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_AlignmentResults", x => x.Id);
                    table.ForeignKey(
                        name: "FK_AlignmentResults_Case3DAssets_Case3DAssetId",
                        column: x => x.Case3DAssetId,
                        principalTable: "Case3DAssets",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.NoAction);
                    table.ForeignKey(
                        name: "FK_AlignmentResults_CaseProducts_CaseProductId",
                        column: x => x.CaseProductId,
                        principalTable: "CaseProducts",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                    table.ForeignKey(
                        name: "FK_AlignmentResults_PhoneModels_PhoneModelId",
                        column: x => x.PhoneModelId,
                        principalTable: "PhoneModels",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "FitValidationResults",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    AlignmentResultId = table.Column<int>(type: "int", nullable: false),
                    FitScore = table.Column<double>(type: "float", nullable: false),
                    CollisionCount = table.Column<int>(type: "int", nullable: false),
                    MaxPenetrationMm = table.Column<double>(type: "float", nullable: true),
                    ClearanceReportJson = table.Column<string>(type: "nvarchar(max)", nullable: false),
                    CameraAlignment = table.Column<string>(type: "nvarchar(60)", maxLength: 60, nullable: false),
                    ButtonAlignment = table.Column<string>(type: "nvarchar(60)", maxLength: 60, nullable: false),
                    PortAlignment = table.Column<string>(type: "nvarchar(60)", maxLength: 60, nullable: false),
                    GeometryConfidence = table.Column<double>(type: "float", nullable: false),
                    FinalStatus = table.Column<string>(type: "nvarchar(40)", maxLength: 40, nullable: false),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_FitValidationResults", x => x.Id);
                    table.ForeignKey(
                        name: "FK_FitValidationResults_AlignmentResults_AlignmentResultId",
                        column: x => x.AlignmentResultId,
                        principalTable: "AlignmentResults",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateIndex(
                name: "IX_AlignmentResults_Case3DAssetId",
                table: "AlignmentResults",
                column: "Case3DAssetId");

            migrationBuilder.CreateIndex(
                name: "IX_AlignmentResults_CaseProductId",
                table: "AlignmentResults",
                column: "CaseProductId");

            migrationBuilder.CreateIndex(
                name: "IX_AlignmentResults_PhoneModelId",
                table: "AlignmentResults",
                column: "PhoneModelId");

            migrationBuilder.CreateIndex(
                name: "IX_Case3DAssets_CaseProductId",
                table: "Case3DAssets",
                column: "CaseProductId");

            migrationBuilder.CreateIndex(
                name: "IX_CaseImages_CaseProductId",
                table: "CaseImages",
                column: "CaseProductId");

            migrationBuilder.CreateIndex(
                name: "IX_CaseProducts_ProductId",
                table: "CaseProducts",
                column: "ProductId");

            migrationBuilder.CreateIndex(
                name: "IX_CaseProducts_TargetPhoneModelId",
                table: "CaseProducts",
                column: "TargetPhoneModelId");

            migrationBuilder.CreateIndex(
                name: "IX_CompatibilityRecords_CaseProductId",
                table: "CompatibilityRecords",
                column: "CaseProductId");

            migrationBuilder.CreateIndex(
                name: "IX_CompatibilityRecords_PhoneModelId",
                table: "CompatibilityRecords",
                column: "PhoneModelId");

            migrationBuilder.CreateIndex(
                name: "IX_FitValidationResults_AlignmentResultId",
                table: "FitValidationResults",
                column: "AlignmentResultId");

            migrationBuilder.CreateIndex(
                name: "IX_Phone3DAssets_PhoneModelId",
                table: "Phone3DAssets",
                column: "PhoneModelId");

            migrationBuilder.CreateIndex(
                name: "IX_PhoneModels_Slug",
                table: "PhoneModels",
                column: "Slug",
                unique: true);

            migrationBuilder.CreateIndex(
                name: "IX_ReconstructionJobs_CaseProductId",
                table: "ReconstructionJobs",
                column: "CaseProductId");
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropTable(
                name: "CaseImages");

            migrationBuilder.DropTable(
                name: "CompatibilityRecords");

            migrationBuilder.DropTable(
                name: "FitValidationResults");

            migrationBuilder.DropTable(
                name: "Phone3DAssets");

            migrationBuilder.DropTable(
                name: "ReconstructionJobs");

            migrationBuilder.DropTable(
                name: "AlignmentResults");

            migrationBuilder.DropTable(
                name: "Case3DAssets");

            migrationBuilder.DropTable(
                name: "CaseProducts");

            migrationBuilder.DropTable(
                name: "PhoneModels");
        }
    }
}
