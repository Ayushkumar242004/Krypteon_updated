import "dotenv/config";
import fs from "fs";
import path from "path";
import { ethers } from "ethers";

async function main() {
  const rpc = process.env.LOCAL_RPC_URL ?? "http://127.0.0.1:8545";
  const pk = process.env.LOCAL_PRIVATE_KEY;
  if (!pk) throw new Error("Set LOCAL_PRIVATE_KEY in your env");

  const provider = new ethers.JsonRpcProvider(rpc);
  const wallet = new ethers.Wallet(pk, provider);

  console.log("Deploying Rewarder with:", wallet.address);

  const artifactPath = path.join(process.cwd(), "artifacts", "contracts", "Rewarder.sol", "Rewarder.json");
  const artifact = JSON.parse(fs.readFileSync(artifactPath, "utf8"));
  const factory = new ethers.ContractFactory(artifact.abi, artifact.bytecode, wallet);

  // Pass your deployed token address here
  const tokenAddress = process.env.TOKEN_ADDRESS || "0xe7f1725E7734CE288F8367e1Bb143E90bb3F0512";
  const rewarder = await factory.deploy(tokenAddress);

  console.log("Waiting for deployment...");
  await rewarder.waitForDeployment();

  const rewarderAddress = await rewarder.getAddress();
  console.log("✅ Rewarder deployed at:", rewarderAddress);
  fs.writeFileSync(path.join(process.cwd(), "scripts", "rewarder_address.txt"), rewarderAddress);
}

main().catch((e) => {
  console.error("Deploy failed:", e);
  process.exit(1);
});
