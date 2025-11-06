// scripts/deploy_local.mjs
import "dotenv/config";
import fs from "fs";
import path from "path";
import { ethers } from "ethers";

async function compileIfNeeded() {
  const artifactPath = path.join(process.cwd(), "artifacts", "contracts", "KrypteonToken.sol", "KrypteonToken.json");
  if (fs.existsSync(artifactPath)) return artifactPath;

  console.log("Artifact not found. Compiling contracts (this may take a moment)...");
  const { exec } = await import("child_process");
  await new Promise((resolve, reject) => {
    exec("npx hardhat compile", (err, stdout, stderr) => {
      if (err) {
        console.error(stderr);
        reject(err);
        return;
      }
      console.log(stdout);
      resolve();
    });
  });

  if (!fs.existsSync(artifactPath)) throw new Error("Compilation finished but artifact still missing: " + artifactPath);
  return artifactPath;
}

async function writeHelpers(tokenAddress) {
  // Save deployed address simply
  const outPath = path.join(process.cwd(), "scripts", "deployed_address.txt");
  fs.writeFileSync(outPath, tokenAddress);
  console.log("Wrote deployed address to", outPath);

  // Write a small backend .env snippet (do NOT overwrite existing .env if it exists)
  const backendEnvPath = path.join(process.cwd(), "backend", ".env.generated");
  const frontendEnvPath = path.join(process.cwd(), "frontend", ".env.generated");

  const backendContents = [
    `TOKEN_ADDRESS=${tokenAddress}`,
    `RPC_URL=${process.env.LOCAL_RPC_URL ?? "http://127.0.0.1:8545"}`,
  ].join("\n");

  const frontendContents = [
    `NEXT_PUBLIC_TOKEN_ADDRESS=${tokenAddress}`,
    `NEXT_PUBLIC_RPC_URL=${process.env.LOCAL_RPC_URL ?? "http://127.0.0.1:8545"}`,
  ].join("\n");

  try {
    fs.writeFileSync(backendEnvPath, backendContents);
    console.log("Wrote backend helper env to", backendEnvPath);
  } catch (e) {
    console.warn("Could not write backend env helper:", e);
  }

  try {
    fs.writeFileSync(frontendEnvPath, frontendContents);
    console.log("Wrote frontend helper env to", frontendEnvPath);
  } catch (e) {
    console.warn("Could not write frontend env helper:", e);
  }
}

async function main() {
  const rpc = process.env.LOCAL_RPC_URL ?? "http://127.0.0.1:8545";
  const pk = process.env.LOCAL_PRIVATE_KEY;
  if (!pk) throw new Error("Set LOCAL_PRIVATE_KEY in your environment (.env)");

  const provider = new ethers.JsonRpcProvider(rpc);
  const wallet = new ethers.Wallet(pk, provider);

  console.log("Deploying with address:", wallet.address);
  const balance = await provider.getBalance(wallet.address);
  console.log("ETH balance:", Number(ethers.formatEther(balance)));

  const artifactPath = await compileIfNeeded();
  const artifact = JSON.parse(fs.readFileSync(artifactPath, "utf8"));

  const factory = new ethers.ContractFactory(artifact.abi, artifact.bytecode, wallet);

  // You already set initial supply to 50M. This is valid as long as <= MAX_SUPPLY.
  const initialSupply = ethers.parseUnits("50000000", 18); // 50M
  const rewardWallet = wallet.address; // use deployer as reward wallet (already minted there)

  console.log("Deploying KrypteonToken...");
  const contract = await factory.deploy(rewardWallet, initialSupply);

  // Wait for deployment (v6)
  console.log("Waiting for deployment transaction to be mined...");
  await contract.waitForDeployment();

  const deployedAddress = await contract.getAddress();
  console.log("✅ Deployed at:", deployedAddress);
  console.log("Tx hash:", contract.deploymentTransaction?.hash ?? "n/a");

  // show rewardWallet balance (token balance)
  try {
    // Create a temporary contract reader using provider
    const tokenReader = new ethers.Contract(deployedAddress, artifact.abi, provider);
    const tokenBal = await tokenReader.balanceOf(rewardWallet);
    console.log("Reward wallet token balance:", ethers.formatUnits(tokenBal, 18));
  } catch (e) {
    console.warn("Could not read token balance (maybe contract not yet indexed):", e.message ?? e);
  }

  // write addresses / helper files
  await writeHelpers(deployedAddress);

  console.log("✅ Deployment completed successfully!");
}

main().catch((e) => {
  console.error("Deploy failed:", e);
  process.exitCode = 1;
});
