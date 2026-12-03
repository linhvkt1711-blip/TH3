using Microsoft.AspNetCore.Identity.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore;
using TH3.Models;

public class ApplicationDbContext : IdentityDbContext<ApplicationUser>
{
    public ApplicationDbContext(DbContextOptions<ApplicationDbContext> options) : base(options)
    {
    }
    public DbSet<Product> Products { get; set; }
    public DbSet<Category> Categories { get; set; }
    public DbSet<ProductImage> ProductImages { get; set; }

    public DbSet<Order> Orders { get; set; }
    public DbSet<OrderDetail> OrderDetails { get; set; }
    public DbSet<UserInteractionLog> UserInteractionLogs { get; set; }
    public DbSet<UserPreference> UserPreferences { get; set; }

    // AI Case 3D Reconstruction & ROCA Alignment Tables
    public DbSet<PhoneCatalogModel> PhoneModels { get; set; }
    public DbSet<Phone3DAsset> Phone3DAssets { get; set; }
    public DbSet<CaseProduct> CaseProducts { get; set; }
    public DbSet<CaseImage> CaseImages { get; set; }
    public DbSet<Case3DAsset> Case3DAssets { get; set; }
    public DbSet<CompatibilityRecord> CompatibilityRecords { get; set; }
    public DbSet<ReconstructionJob> ReconstructionJobs { get; set; }
    public DbSet<AlignmentResult> AlignmentResults { get; set; }
    public DbSet<FitValidationResult> FitValidationResults { get; set; }

    protected override void OnModelCreating(ModelBuilder builder)
    {
        base.OnModelCreating(builder);

        builder.Entity<PhoneCatalogModel>()
            .HasIndex(p => p.Slug)
            .IsUnique();

        builder.Entity<CaseProduct>()
            .HasOne(c => c.TargetPhoneModel)
            .WithMany()
            .HasForeignKey(c => c.TargetPhoneModelId)
            .OnDelete(DeleteBehavior.Restrict);

        builder.Entity<CaseProduct>()
            .HasOne(c => c.StoreProduct)
            .WithMany()
            .HasForeignKey(c => c.ProductId)
            .OnDelete(DeleteBehavior.SetNull);

        builder.Entity<CompatibilityRecord>()
            .HasOne(r => r.PhoneModel)
            .WithMany()
            .HasForeignKey(r => r.PhoneModelId)
            .OnDelete(DeleteBehavior.Restrict);

        builder.Entity<AlignmentResult>()
            .HasOne(a => a.PhoneModel)
            .WithMany()
            .HasForeignKey(a => a.PhoneModelId)
            .OnDelete(DeleteBehavior.Restrict);

        builder.Entity<AlignmentResult>()
            .HasOne(a => a.Case3DAsset)
            .WithMany()
            .HasForeignKey(a => a.Case3DAssetId)
            .OnDelete(DeleteBehavior.NoAction);
    }
}