"use client";
import React, { useEffect, useState } from "react";
import { ethers } from "ethers";

const ERC20_ABI = [
  "function name() view returns (string)",
  "function symbol() view returns (string)",
  "function balanceOf(address) view returns (uint256)",
  "function totalSupply() view returns (uint256)",
  "function transfer(address to, uint256 amount) returns (bool)",
  "function decimals() view returns (uint8)",
  "function owner() view returns (address)"
];

declare global {
  interface Window {
    ethereum?: ethers.Eip1193Provider;
  }
}

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";
const DEFAULT_TEST_ADDRESSES = [
  "0x5FbDB2315678afecb367f032d93F642f64180aa3",
  "0xe7f1725E7734CE288F8367e1Bb143E90bb3F0512",
  "0x9fE46736679d2D9a65F0992F2272dE9f3c7fa6e0",
  "0xCf7Ed3AccA5a467e9e704C703E8D87F634fB0Fc9",
];

export default function App() {
  const [provider, setProvider] = useState<ethers.BrowserProvider | null>(null);
  const [signer, setSigner] = useState<ethers.Signer | null>(null);
  const [account, setAccount] = useState<string>("");
  const [connected, setConnected] = useState<boolean>(false);
  const [contract, setContract] = useState<ethers.Contract | null>(null);

  const [ethBalance, setEthBalance] = useState<string>("0");
  const [tokenBalance, setTokenBalance] = useState<string>("0");
  const [tokenSymbol, setTokenSymbol] = useState<string>("KPT");
  const [tokenDecimals, setTokenDecimals] = useState<number>(18);

  const [status, setStatus] = useState<string>("");
  const [isClaiming, setIsClaiming] = useState<boolean>(false);
  const [contractAddress, setContractAddress] = useState<string>("");

  const [claimedModules, setClaimedModules] = useState<string[]>([]);
  const MODULES = [
    { id: "module1", name: "Blockchain Basics", amount: "50" },
    { id: "module2", name: "Smart Contracts", amount: "50" },
    { id: "module3", name: "DeFi Fundamentals", amount: "50" },
  ];

  // Setup local network in MetaMask
  const setupLocalNetwork = async () => {
    if (!window.ethereum) return false;
    try {
      await window.ethereum.request({
        method: "wallet_addEthereumChain",
        params: [
          {
            chainId: "0x7A69",
            chainName: "Hardhat Local",
            rpcUrls: ["http://localhost:8545"],
            nativeCurrency: { name: "Ethereum", symbol: "ETH", decimals: 18 },
          },
        ],
      });
      return true;
    } catch (error: any) {
      return await switchToLocalNetwork();
    }
  };

  const switchToLocalNetwork = async () => {
    if (!window.ethereum) return false;
    try {
      await window.ethereum.request({
        method: "wallet_switchEthereumChain",
        params: [{ chainId: "0x7A69" }],
      });
      return true;
    } catch (error: any) {
      return await setupLocalNetwork();
    }
  };

  // Connect wallet
  async function connectWallet() {
    if (!window.ethereum) {
      setStatus("No Web3 wallet detected. Install MetaMask.");
      return;
    }

    try {
      await switchToLocalNetwork();

      const accounts = await window.ethereum.request({ method: "eth_requestAccounts" });
      if (!accounts || accounts.length === 0) {
        setStatus("No accounts found. Please unlock MetaMask.");
        return;
      }

      const p = new ethers.BrowserProvider(window.ethereum);
      const s = await p.getSigner();
      const addr = await s.getAddress();

      setProvider(p);
      setSigner(s);
      setAccount(addr);
      setConnected(true);
      setStatus("Wallet connected!");

      await refreshETHBalance(p, addr);
      await findContract(p, s);
    } catch (err: any) {
      if (err.code === 4001) setStatus("Connection rejected by user.");
      else setStatus("Connection error: " + (err?.message ?? String(err)));
    }
  }

  async function refreshETHBalance(p: ethers.BrowserProvider, addr: string) {
    try {
      const ethBal = await p.getBalance(addr);
      setEthBalance(ethers.formatEther(ethBal));
    } catch (err) {
      console.error("ETH Balance error:", err);
    }
  }

  async function findContract(p: ethers.BrowserProvider, s: ethers.Signer) {
    // If user provided contractAddress input, try that first
    const addresses = contractAddress ? [contractAddress, ...DEFAULT_TEST_ADDRESSES] : DEFAULT_TEST_ADDRESSES;

    for (const address of addresses) {
      try {
        const testContract = new ethers.Contract(address, ERC20_ABI, p);
        const code = await p.getCode(address);
        if (!code || code === "0x") continue;

        // try to read name to ensure it's a token
        const name = await testContract.name();
        const contractWithSigner = new ethers.Contract(address, ERC20_ABI, s);
        setContract(contractWithSigner);
        setContractAddress(address);
        setStatus(`Connected to ${name} contract`);

        // decimals & symbol
        try {
          const dec = await testContract.decimals();
          setTokenDecimals(Number(dec));
        } catch {
          setTokenDecimals(18);
        }
        try {
          const sym = await testContract.symbol();
          setTokenSymbol(sym);
        } catch {}

        await refreshTokenBalance(contractWithSigner, await s.getAddress());
        // load claimed modules from localStorage and try to reconcile with backend
        loadClaimedModules(await s.getAddress());
        return;
      } catch (error) {
        continue;
      }
    }

    setStatus("Connected to wallet but no contract found.");
  }

  async function refreshTokenBalance(c: ethers.Contract, addr: string) {
    try {
      const tokenBal = await c.balanceOf(addr);
      const formattedToken = ethers.formatUnits(tokenBal, tokenDecimals);
      setTokenBalance(formattedToken);
    } catch (err) {
      setTokenBalance("0");
    }
  }

  async function refreshAllBalances() {
    if (!provider || !account) return;
    await refreshETHBalance(provider, account);
    if (contract) await refreshTokenBalance(contract, account);
    // also try backend balance
    try {
      const bal = await fetchBalanceFromBackend(account);
      if (bal) setTokenBalance(bal);
    } catch {
      // ignore
    }
  }

  const connectToContract = async (address: string) => {
    if (!provider || !signer) {
      setStatus("Connect wallet first");
      return;
    }
    try {
      const contractWithSigner = new ethers.Contract(address, ERC20_ABI, signer);
      setContract(contractWithSigner);
      setContractAddress(address);

      const name = await contractWithSigner.name();
      setStatus(`Connected to ${name}`);

      try {
        const dec = await contractWithSigner.decimals();
        setTokenDecimals(Number(dec));
      } catch {}
      try {
        const sym = await contractWithSigner.symbol();
        setTokenSymbol(sym);
      } catch {}

      await refreshTokenBalance(contractWithSigner, account);
      // reconcile claimed modules
      loadClaimedModules(account);
    } catch (error) {
      setStatus("Failed to connect to contract");
    }
  };

  // -------------------------
  // Backend helper functions
  // -------------------------
  async function claimViaBackend(userAddress: string, moduleId: string, amountTokens: string) {
    const resp = await fetch(`${BACKEND_URL}/api/claim`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        userAddress,
        moduleId,
        amount: amountTokens,
      }),
    });

    if (!resp.ok) {
      const text = await resp.text();
      throw new Error(`Backend claim failed: ${resp.status} ${text}`);
    }
    return await resp.json();
  }

  async function checkHasClaimedBackend(userAddress: string, moduleId: string) {
    const url = `${BACKEND_URL}/api/has_claimed?userAddress=${encodeURIComponent(userAddress)}&moduleId=${encodeURIComponent(
      moduleId
    )}`;
    const resp = await fetch(url);
    if (!resp.ok) {
      throw new Error("has_claimed check failed");
    }
    const body = await resp.json();
    return body.hasClaimed === true;
  }

  async function fetchBalanceFromBackend(address: string) {
    const resp = await fetch(`${BACKEND_URL}/api/balance/${address}`);
    if (!resp.ok) throw new Error("Balance fetch failed");
    const body = await resp.json();
    return body.balance;
  }

  async function fetchRewardWalletBalance() {
    const resp = await fetch(`${BACKEND_URL}/api/reward_wallet_balance`);
    if (!resp.ok) throw new Error("Reward wallet fetch failed");
    return await resp.json();
  }

  // -------------------------
  // Claim handling (frontend -> backend)
  // -------------------------
  const handleClaimModule = async (moduleId: string, moduleName: string, amountTokens = "50") => {
    if (!account) {
      setStatus("Connect wallet first");
      return;
    }

    if (!contract) {
      setStatus("Connect the token contract first");
      return;
    }

    // Prevent double clicks
    if (isClaiming) return;
    setIsClaiming(true);
    setStatus(`Submitting claim for ${moduleName} to backend...`);

    try {
      // 1) Check on-chain via backend if possible
      try {
        const already = await checkHasClaimedBackend(account, moduleId);
        if (already) {
          setStatus(`${moduleName} already claimed (on-chain).`);
          markModuleClaimedLocal(moduleId);
          setIsClaiming(false);
          return;
        }
      } catch {
        // ignore; fallback to localStorage
      }

      // 2) Submit the claim to backend (backend signs & calls rewarder.claimReward)
      const res = await claimViaBackend(account, moduleId, amountTokens);
      if (res?.txHash) {
        setStatus(`Claim submitted and processed. tx: ${res.txHash}`);
      } else if (res?.success) {
        setStatus("Claim request accepted by backend.");
      } else {
        setStatus("Claim request completed.");
      }

      // 3) Mark as claimed locally and refresh balance
      markModuleClaimedLocal(moduleId);

      // small delay to allow backend to complete finalization (if needed)
      setTimeout(async () => {
        try {
          // prefer backend balance for canonical value
          const bal = await fetchBalanceFromBackend(account);
          if (bal) setTokenBalance(bal);
        } catch {
          // fallback to on-chain read
          if (contract) await refreshTokenBalance(contract, account);
        }
      }, 1500);
    } catch (err: any) {
      setStatus(`Claim failed: ${err?.message ?? String(err)}`);
      console.error("Claim error:", err);
    } finally {
      setIsClaiming(false);
    }
  };

  const handleWelcomeBonus = async () => {
    // Keep existing local transfer path as fallback (but recommended: backend should handle welcome)
    if (!contract || !signer) {
      setStatus("Connect wallet and contract first");
      return;
    }
    if (isClaiming) return;
    setIsClaiming(true);
    setStatus("Attempting to claim Welcome Bonus (100 KPT) via backend...");

    try {
      // Prefer backend call for welcome bonus — backend will call claimReward(moduleId "welcome" maybe)
      // but since backend expects moduleId, we'll use "welcome"
      const res = await claimViaBackend(account, "welcome", "100");
      if (res?.txHash) {
        setStatus(`Welcome claim processed. tx: ${res.txHash}`);
      } else {
        setStatus("Welcome claim submitted to backend.");
      }

      // refresh balance
      setTimeout(async () => {
        try {
          const bal = await fetchBalanceFromBackend(account);
          if (bal) setTokenBalance(bal);
        } catch {
          if (contract) await refreshTokenBalance(contract, account);
        }
      }, 1500);
    } catch (err: any) {
      // fallback to direct transfer attempt (if backend not available)
      try {
        setStatus("Backend failed — falling back to direct transfer attempt...");
        const recipient = await signer.getAddress();
        const amount = ethers.parseUnits("100", tokenDecimals);
        const tx = await contract.transfer(recipient, amount);
        setStatus(`Transaction sent — waiting for confirmation (tx: ${tx.hash})...`);
        await tx.wait();
        setStatus(`Welcome bonus successful — 100 KPT transferred to ${recipient}`);
        await refreshTokenBalance(contract, recipient);
      } catch (e: any) {
        setStatus(`Welcome claim failed: ${e?.message ?? String(e)}`);
      }
    } finally {
      setIsClaiming(false);
    }
  };

  // -------------------------
  // localStorage helpers for quick UI-blocking
  // -------------------------
  function markModuleClaimedLocal(moduleId: string) {
    const key = "krypteon_claimed_modules";
    const raw = localStorage.getItem(key) || "[]";
    const arr: string[] = JSON.parse(raw);
    if (!arr.includes(moduleId)) {
      const newArr = Array.from(new Set([...arr, moduleId]));
      localStorage.setItem(key, JSON.stringify(newArr));
      setClaimedModules(newArr);
    } else {
      setClaimedModules(arr);
    }
  }

  async function loadClaimedModules(userAddr?: string) {
    // load local
    try {
      const raw = localStorage.getItem("krypteon_claimed_modules") || "[]";
      const arr: string[] = JSON.parse(raw);
      setClaimedModules(arr);
    } catch {
      setClaimedModules([]);
    }

    // try to reconcile with backend on-chain hasClaimed (for each module)
    if (!userAddr) return;
    try {
      for (const m of MODULES) {
        try {
          const has = await checkHasClaimedBackend(userAddr, m.id);
          if (has) markModuleClaimedLocal(m.id);
        } catch {
          // ignore if backend call fails
        }
      }
    } catch {
      // ignore all
    }
  }

  // Auto-connect on page load
  useEffect(() => {
    const autoConnect = async () => {
      if (window.ethereum) {
        try {
          const accounts = await window.ethereum.request({ method: "eth_accounts" });
          if (accounts.length > 0) {
            await connectWallet();
          }
        } catch (err) {
          console.error("Auto-connect failed");
        }
      }
    };
    autoConnect();
    // load claimed modules from localStorage even before connect
    try {
      const raw = localStorage.getItem("krypteon_claimed_modules") || "[]";
      setClaimedModules(JSON.parse(raw));
    } catch {
      setClaimedModules([]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="min-h-screen bg-gray-50 p-4">
      <div className="max-w-2xl mx-auto bg-white shadow-lg rounded-lg p-6">
        <h1 className="text-3xl font-bold text-center mb-6 text-blue-600">Krypteon — Learning Rewards</h1>

        {/* Balance Display */}
        <div className="mb-6 grid grid-cols-2 gap-4">
          <div className="p-4 border-2 border-gray-200 rounded-lg bg-white text-center">
            <div className="text-lg font-bold text-gray-800">{ethBalance} ETH</div>
            <div className="text-sm text-gray-600">ETH Balance</div>
          </div>
          <div className="p-4 border-2 border-gray-200 rounded-lg bg-white text-center">
            <div className="text-lg font-bold text-gray-800">
              {tokenBalance} {tokenSymbol}
            </div>
            <div className="text-sm text-gray-600">KPT Balance</div>
          </div>
        </div>

        {/* Connection Status */}
        <div className="mb-6">
          {!connected ? (
            <button className="w-full px-4 py-3 bg-green-600 text-white rounded-lg hover:bg-green-700 font-bold text-lg" onClick={connectWallet}>
              Connect Wallet
            </button>
          ) : (
            <div className="text-center p-3 bg-green-100 rounded-lg border border-green-300">
              <div className="font-semibold text-green-800">✅ Wallet Connected</div>
              <div className="text-xs text-green-600 font-mono mt-1">
                {account.slice(0, 8)}...{account.slice(-6)}
              </div>
            </div>
          )}
        </div>

        {/* Contract Address Input */}
        <div className="mb-6 p-4 bg-blue-500 rounded-lg">
          <div className="text-sm font-semibold mb-2">Contract Address</div>
          <div className="flex gap-2">
            <input type="text" placeholder="Enter contract address" className="flex-1 px-3 py-2 border rounded text-sm" value={contractAddress} onChange={(e) => setContractAddress(e.target.value)} />
            <button className="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700 text-sm" onClick={() => connectToContract(contractAddress)}>
              Connect
            </button>
          </div>
        </div>

        {/* Learning Modules */}
        <div className="mb-6 p-4 border rounded-lg bg-white">
          <h2 className="font-bold text-xl mb-4 text-center">Learning Modules</h2>
          <p className="text-sm text-gray-600 text-center mb-4">Complete modules and claim 50 KPT tokens each!</p>

          <div className="space-y-3">
            {MODULES.map((module) => {
              const isClaimed = claimedModules.includes(module.id);
              return (
                <div key={module.id} className="flex items-center justify-between p-3 border rounded hover:bg-gray-50">
                  <div className="flex items-center space-x-3">
                    <div className={`w-3 h-3 rounded-full ${isClaimed ? "bg-green-500" : "bg-blue-500"}`}></div>
                    <span className="font-medium">{module.name}</span>
                  </div>
                  <button
                    onClick={() => handleClaimModule(module.id, module.name, module.amount)}
                    disabled={isClaimed || isClaiming || !contract}
                    className={`px-4 py-2 rounded text-sm ${isClaimed ? "bg-gray-400 text-white" : "bg-indigo-600 text-white hover:bg-indigo-700"}`}
                  >
                    {isClaimed ? "Claimed ✓" : `Claim ${module.amount} ${tokenSymbol}`}
                  </button>
                </div>
              );
            })}
          </div>
        </div>

        {/* Quick Actions */}
        <div className="mb-6 p-4 border rounded-lg bg-yellow-50">
          <h2 className="font-bold mb-3">Quick Actions</h2>
          <button className="w-full px-4 py-3 bg-purple-600 text-white rounded-lg hover:bg-purple-700 disabled:bg-gray-400 font-semibold" onClick={() => handleWelcomeBonus()} disabled={isClaiming || !contract}>
            🎁 Claim Welcome Bonus (100 KPT)
          </button>
        </div>

        {/* Status Display */}
        <div className="mb-4 p-3 bg-blue-500 rounded-lg border border-blue-200">
          <div className="text-sm font-semibold text-blue-800">Status</div>
          <div className="text-sm mt-1 break-all">{status || "Ready to connect..."}</div>
        </div>

        {/* Action Buttons */}
        <div className="flex gap-2">
          <button className="flex-1 px-4 py-2 bg-gray-600 text-white rounded hover:bg-gray-700 font-medium" onClick={() => refreshAllBalances()}>
            🔄 Refresh
          </button>
          <button className="flex-1 px-4 py-2 bg-red-600 text-white rounded hover:bg-red-700 font-medium" onClick={() => setStatus("")}>
            Clear Status
          </button>
        </div>
      </div>
    </div>
  );
}
