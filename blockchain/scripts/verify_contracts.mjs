// scripts/verify.mjs
import { ethers } from "ethers";

async function main() {
  const provider = new ethers.JsonRpcProvider("http://127.0.0.1:8545");
  const contract = new ethers.Contract(
    "0xCf7Ed3AccA5a467e9e704C703E8D87F634fB0Fc9",
    [
      "function name() view returns (string)",
      "function symbol() view returns (string)",
      "function totalSupply() view returns (uint256)"
    ],
    provider
  );

  console.log("Name:", await contract.name());
  console.log("Symbol:", await contract.symbol());
  console.log("Total Supply:", await contract.totalSupply());
}

main().catch(console.error);