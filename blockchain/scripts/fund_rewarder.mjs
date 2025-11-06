// scripts/fund_rewarder_direct.mjs
import dotenv from "dotenv";
dotenv.config();
import fs from "fs";
import { ethers } from "ethers";

async function main() {
  const RPC = process.env.RPC_URL || "http://127.0.0.1:8545";
  const OWNER_PK = process.env.OWNER_PRIVATE_KEY;
  if (!OWNER_PK) throw new Error("Set OWNER_PRIVATE_KEY in .env");

  // Either read from env, or hardcode your addresses here:
  const TOKEN = process.env.TOKEN_ADDRESS || "0xe7f1725E7734CE288F8367e1Bb143E90bb3F0512";
  const REWARDER = process.env.REWARDER_ADDRESS || "0x5FbDB2315678afecb367f032d93F642f64180aa3";

  // load artifact to build contract interface
  const artifactPath = "./artifacts/contracts/KrypteonToken.sol/KrypteonToken.json";
  if (!fs.existsSync(artifactPath)) throw new Error("Compile first: artifact not found");

  const provider = new ethers.JsonRpcProvider(RPC);
  const wallet = new ethers.Wallet(OWNER_PK, provider);
  console.log("Funding from:", wallet.address);

  const artifact = JSON.parse(fs.readFileSync(artifactPath, "utf8"));
  const token = new ethers.Contract(TOKEN, artifact.abi, wallet);

  const before = await token.balanceOf(REWARDER);
  console.log("Rewarder balance before:", ethers.formatUnits(before, 18));

  const fundAmount = ethers.parseUnits("1000000", 18); // change amount if you like
  const tx = await token.transfer(REWARDER, fundAmount);
  console.log("Sent tx:", tx.hash);
  await tx.wait();
  const after = await token.balanceOf(REWARDER);
  console.log("Rewarder balance after:", ethers.formatUnits(after, 18));
}

main().catch((e) => {
  console.error("Funding failed:", e);
  process.exitCode = 1;
});
