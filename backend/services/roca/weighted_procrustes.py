import torch


def weighted_procrustes(q: torch.Tensor, p: torch.Tensor, weights: torch.Tensor, scale: torch.Tensor):
    """
    q: [N, 3] canonical NOC points
    p: [N, 3] observed camera/world 3D points
    weights: [N] correspondence confidence
    scale: [3] CAD scale

    Returns rotation, translation, scale, weighted_error, and aligned_points
    using row-vector convention: transformed = (q * scale) @ R + t.
    """
    assert q.ndim == 2 and q.shape[1] == 3
    assert p.shape == q.shape
    assert weights.ndim == 1 and weights.shape[0] == q.shape[0]

    w = weights.clamp(min=0)
    w = w / w.sum().clamp(min=1e-8)

    q_scaled = q * scale.reshape(1, 3)

    q_mean = (q_scaled * w[:, None]).sum(dim=0)
    p_mean = (p * w[:, None]).sum(dim=0)

    X = q_scaled - q_mean
    Y = p - p_mean

    H = X.T @ (w[:, None] * Y)

    U, S, Vh = torch.linalg.svd(H)

    det = torch.det(U @ Vh)

    D = torch.eye(3, device=q.device, dtype=q.dtype)
    D[2, 2] = torch.where(
        det < 0,
        torch.tensor(-1.0, device=q.device, dtype=q.dtype),
        torch.tensor(1.0, device=q.device, dtype=q.dtype),
    )

    # Row-vector convention:
    # transformed = q_scaled @ R + t
    R = U @ D @ Vh

    t = p_mean - q_mean @ R

    aligned = q_scaled @ R + t

    errors = torch.linalg.norm(aligned - p, dim=1)

    weighted_error = (errors * w).sum()

    return {
        "rotation": R,
        "translation": t,
        "scale": scale,
        "weighted_error": weighted_error,
        "aligned_points": aligned,
    }


def irls_weighted_procrustes(
    q: torch.Tensor,
    p: torch.Tensor,
    weights: torch.Tensor,
    scale: torch.Tensor,
    num_iters: int = 3,
):
    """
    ROCA IRLS Weighted Procrustes (ROCA paper Eq. 7-9 & alignment_ops.irls):
    Iteratively refines correspondence weights w_k = init_w_k / max(residual_k, 1e-5)
    before re-solving orthogonal SVD rotation and weighted translation.
    """
    iters = max(1, int(num_iters))
    base_w = weights.clamp(min=0)
    cur_w = base_w.clone()
    res = None

    for it in range(iters):
        res = weighted_procrustes(q, p, cur_w, scale)
        if it == iters - 1:
            break
        residuals = torch.linalg.norm(res["aligned_points"] - p, dim=1).clamp(min=1e-5)
        cur_w = (base_w / residuals).clamp(min=1e-6)

    assert res is not None
    res["weights"] = cur_w
    res["iterations"] = iters
    return res


