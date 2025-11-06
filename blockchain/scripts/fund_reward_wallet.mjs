// scripts/fund_reward_wallet.mjs
import "dotenv/config";
import fs from "fs";
import path from "path";
import { ethers } from "ethers";

async function main() {
  const rpc = process.env.LOCAL_RPC_URL ?? "http://127.0.0.1:8545";
  const pk = process.env.LOCAL_PRIVATE_KEY; // Account #0 private key
  const provider = new ethers.JsonRpcProvider(rpc);
  const wallet = new ethers.Wallet(pk, provider);

  const deployedPath = path.join(process.cwd(), "scripts", "deployed_address.txt");
  const contractAddress = fs.readFileSync(deployedPath, "utf8").trim();

  const artifactPath = path.join(process.cwd(), "artifacts", "contracts", "KrypteonToken.sol", "KrypteonToken.json");
  const artifact = JSON.parse(fs.readFileSync(artifactPath, "utf8"));

  const contract = new ethers.Contract(contractAddress, artifact.abi, wallet);

  // Check reward wallet balance
  const rewardWallet = await contract.rewardWallet();
  const balance = await contract.balanceOf(rewardWallet);
  console.log("Reward wallet balance:", ethers.formatUnits(balance, 18), "KPT");

  // If balance is low, mint more tokens to reward wallet
  if (balance < ethers.parseUnits("100000", 18)) {
    console.log("Minting tokens to reward wallet...");
    const tx = await contract.ownerMint(rewardWallet, ethers.parseUnits("1000000", 18));
    await tx.wait();
    console.log("Minted 1,000,000 KPT to reward wallet");
  }
}

main().catch(console.error);