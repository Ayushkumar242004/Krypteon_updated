// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "@openzeppelin/contracts/access/Ownable.sol";
import "@openzeppelin/contracts/token/ERC20/IERC20.sol";

/// @title Rewarder - Manages learning reward distribution for Krypteon
/// @notice The backend (owner) calls claimReward() to reward users when they complete modules.
contract Rewarder is Ownable {
    IERC20 public immutable token;

    // Track claimed modules to prevent duplicates
    mapping(address => mapping(string => bool)) public hasClaimed;

    event RewardClaimed(address indexed user, string moduleId, uint256 amount);

    // NOTE: do NOT call Ownable(msg.sender) — Ownable constructor runs automatically.
    constructor(address tokenAddress) {
        require(tokenAddress != address(0), "Invalid token");
        token = IERC20(tokenAddress);
    }

    /// @notice Claim a reward for a specific module. Can only be called by the owner (backend).
    function claimReward(address user, string calldata moduleId, uint256 amount) external onlyOwner {
        require(user != address(0), "Invalid user");
        require(!hasClaimed[user][moduleId], "Already claimed");
        hasClaimed[user][moduleId] = true;
        require(token.transfer(user, amount), "Token transfer failed");
        emit RewardClaimed(user, moduleId, amount);
    }
}
