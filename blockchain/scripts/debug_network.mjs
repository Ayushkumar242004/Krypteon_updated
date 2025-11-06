// scripts/debug_network.mjs
import { ethers } from "ethers";

async function main() {
    console.log("🔍 Network Debug Info");
    
    // Test direct connection to Hardhat
    const hardhatProvider = new ethers.JsonRpcProvider("http://127.0.0.1:8545");
    
    try {
        const blockNumber = await hardhatProvider.getBlockNumber();
        console.log("✅ Hardhat node responding. Block:", blockNumber);
        
        const accounts = await hardhatProvider.send("eth_accounts", []);
        console.log("📝 Hardhat accounts:", accounts.length);
        
        if (accounts.length > 0) {
            const balance = await hardhatProvider.getBalance(accounts[0]);
            console.log("💰 Account #0 balance:", ethers.formatEther(balance), "ETH");
        }
    } catch (e) {
        console.log("❌ Cannot connect to Hardhat node:", e.message);
    }
}

main().catch(console.error);