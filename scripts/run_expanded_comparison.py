"""Run all NewsRank benchmark experiments from one command."""

import argparse
import json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto",
                        help="Device for MiniLM and NRMS. Tree and linear models use CPU.")
    parser.add_argument("--i-accepted-microsoft-research-terms", action="store_true")
    args = parser.parse_args()
    if not args.i_accepted_microsoft_research_terms:
        parser.error("Read and accept Microsoft's research terms before processing MIND data.")

    import torch

    from newsrank.model_comparison import run

    cuda_available = torch.cuda.is_available()
    if args.device == "cuda" and not cuda_available:
        parser.error("PyTorch cannot see a CUDA GPU. Check nvidia-smi and your CUDA PyTorch install.")
    device = ("cuda" if cuda_available else "cpu") if args.device == "auto" else args.device
    print(f"MiniLM and NRMS device: {device}", flush=True)
    print(json.dumps(run(accepted_research_terms=True, expanded_device=device), indent=2))


if __name__ == "__main__":
    main()
