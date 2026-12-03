import torch


def depth_to_camera_points(depth: torch.Tensor, mask: torch.Tensor, K: torch.Tensor, stride: int = 4):
    """
    Back-project valid masked depth pixels into camera-space 3D points.

    depth: [H, W]
    mask: [H, W] (case_mask only; pixels outside mask are excluded)
    K: [3, 3] camera intrinsic matrix
    """
    assert depth.ndim == 2
    assert mask.shape == depth.shape
    assert K.shape == (3, 3)

    H, W = depth.shape
    device = depth.device

    ys, xs = torch.meshgrid(
        torch.arange(0, H, stride, device=device),
        torch.arange(0, W, stride, device=device),
        indexing="ij",
    )

    valid = (
        mask[ys, xs].bool()
        & torch.isfinite(depth[ys, xs])
        & (depth[ys, xs] > 0)
    )

    u = xs[valid].float()
    v = ys[valid].float()

    z = depth[ys[valid], xs[valid]].float()

    fx = K[0, 0]
    fy = K[1, 1]
    cx = K[0, 2]
    cy = K[1, 2]

    x = (u - cx) * z / fx
    y = (v - cy) * z / fy

    points = torch.stack([x, y, z], dim=1)
    pixels = torch.stack([u, v], dim=1)

    return pixels, points

