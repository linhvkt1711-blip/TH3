using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace TH3.Migrations
{
    /// <inheritdoc />
    public partial class AddSmartTemplateGeometryAppearance : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropForeignKey(
                name: "FK_AlignmentResults_Case3DAssets_Case3DAssetId",
                table: "AlignmentResults");

            migrationBuilder.AddColumn<string>(
                name: "AppearanceJson",
                table: "Case3DAssets",
                type: "nvarchar(max)",
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "GeometryMeshUrl",
                table: "Case3DAssets",
                type: "nvarchar(500)",
                maxLength: 500,
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "GeometrySignature",
                table: "Case3DAssets",
                type: "nvarchar(64)",
                maxLength: 64,
                nullable: true);

            migrationBuilder.AddColumn<bool>(
                name: "ReusedGeometry",
                table: "Case3DAssets",
                type: "bit",
                nullable: false,
                defaultValue: false);

            migrationBuilder.AddColumn<string>(
                name: "TemplateGroup",
                table: "Case3DAssets",
                type: "nvarchar(60)",
                maxLength: 60,
                nullable: true);

            migrationBuilder.AddForeignKey(
                name: "FK_AlignmentResults_Case3DAssets_Case3DAssetId",
                table: "AlignmentResults",
                column: "Case3DAssetId",
                principalTable: "Case3DAssets",
                principalColumn: "Id");
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropForeignKey(
                name: "FK_AlignmentResults_Case3DAssets_Case3DAssetId",
                table: "AlignmentResults");

            migrationBuilder.DropColumn(
                name: "AppearanceJson",
                table: "Case3DAssets");

            migrationBuilder.DropColumn(
                name: "GeometryMeshUrl",
                table: "Case3DAssets");

            migrationBuilder.DropColumn(
                name: "GeometrySignature",
                table: "Case3DAssets");

            migrationBuilder.DropColumn(
                name: "ReusedGeometry",
                table: "Case3DAssets");

            migrationBuilder.DropColumn(
                name: "TemplateGroup",
                table: "Case3DAssets");

            migrationBuilder.AddForeignKey(
                name: "FK_AlignmentResults_Case3DAssets_Case3DAssetId",
                table: "AlignmentResults",
                column: "Case3DAssetId",
                principalTable: "Case3DAssets",
                principalColumn: "Id",
                onDelete: ReferentialAction.SetNull);
        }
    }
}
