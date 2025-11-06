// scripts/verify_deployment.mjs
import { ethers } from "ethers";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

async function main() {
  const provider = new ethers.JsonRpcProvider("http://127.0.0.1:8545");
  const contractAddress = "0x5FbDB2315678afecb367f032d93F642f64180aa3";
  
  // Load the FULL ABI from your artifact - FIXED IMPORT
  const artifactPath = path.join(__dirname, "..", "artifacts", "contracts", "KrypteonToken.sol", "KrypteonToken.json");
  const artifact = JSON.parse(fs.readFileSync(artifactPath, "utf8"));
  
  const contract = new ethers.Contract(contractAddress, artifact.abi, provider);
  
  console.log("🔍 Testing contract at:", contractAddress);
  
  try {
    const code = await provider.getCode(contractAddress);
    console.log("✅ Contract code length:", code.length, "characters");
    console.log("✅ Contract exists:", code !== "0x");
    
    if (code === "0x") {
      console.log("❌ Contract doesn't exist at this address!");
      return;
    }
    
    console.log("✅ Name:", await contract.name());
    console.log("✅ Symbol:", await contract.symbol());
    
    // Test with account #1 from Hardhat
    const testAddress = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8";
    console.log("✅ Balance of test address:", await contract.balanceOf(testAddress));
    
    // Test constants
    console.log("✅ MAX_SUPPLY:", await contract.MAX_SUPPLY());
    console.log("✅ LEARNING_REWARD:", await contract.LEARNING_REWARD());
    
    // Test mappings
    console.log("✅ Learning count for test address:", await contract.learningCount(testAddress));
    console.log("✅ Last learning completion:", await contract.lastLearningCompletion(testAddress));
    
    // Test reward wallet
    console.log("✅ Reward wallet:", await contract.rewardWallet());
    
  } catch (error) {
    console.log("❌ Error testing function:", error.message);
  }
}

main().catch(console.error);