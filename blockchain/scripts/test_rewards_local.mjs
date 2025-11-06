// scripts/test_rewards_local.mjs
import "dotenv/config";
import fs from "fs";
import path from "path";
import { ethers } from "ethers";

async function main() {
  const rpc = process.env.LOCAL_RPC_URL ?? "http://127.0.0.1:8545";

  // PRIVATE KEY OF A SECOND ACCOUNT (Account #1 from local node) to act as a user
  const userPk = process.env.LOCAL_TESTER_PK;
  if (!userPk) throw new Error("Set LOCAL_TESTER_PK to a second account private key (from hardhat node output)");

  const provider = new ethers.JsonRpcProvider(rpc);
  const userWallet = new ethers.Wallet(userPk, provider);

  // get deployed address
  const deployedPath = path.join(process.cwd(), "scripts", "deployed_address.txt");
  if (!fs.existsSync(deployedPath)) throw new Error("deployed_address.txt not found. Run deploy_local.mjs first.");
  const contractAddress = fs.readFileSync(deployedPath, "utf8").trim();

  // Load artifact
  const artifactPath = path.join(process.cwd(), "artifacts", "contracts", "KrypteonToken.sol", "KrypteonToken.json");
  const artifact = JSON.parse(fs.readFileSync(artifactPath, "utf8"));

  // connect contract with user signer
  const token = new ethers.Contract(contractAddress, artifact.abi, userWallet);

  console.log("User address:", userWallet.address);
  console.log("User ETH:", Number(ethers.formatEther(await provider.getBalance(userWallet.address))));

  // Try claimWelcomeBonus
  try {
    console.log("Calling claimWelcomeBonus()");
    const tx = await token.claimWelcomeBonus();
    await tx.wait();
    console.log("claimWelcomeBonus tx:", tx.hash);
  } catch (err) {
    console.error("claimWelcomeBonus failed:", err);
  }

  // Check token balance
  const balanceToken = await token.balanceOf(userWallet.address);
  console.log("User token balance (KPT):", ethers.formatUnits(balanceToken, 18));

  // Try completeLearningModule (should work after 1 hour wait guard; but user hasn't called before)
  try {
    console.log("Calling completeLearningModule('module1')");
    const tx2 = await token.completeLearningModule("module1");
    await tx2.wait();
    console.log("completeLearningModule tx:", tx2.hash);
  } catch (err) {
    console.error("completeLearningModule failed:", err);
  }

  const balanceAfter = await token.balanceOf(userWallet.address);
  console.log("User token balance after (KPT):", ethers.formatUnits(balanceAfter, 18));
}

main().catch((e) => {
  console.error("Test failed:", e);
  process.exitCode = 1;
});
