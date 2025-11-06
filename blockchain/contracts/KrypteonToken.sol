// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import "@openzeppelin/contracts/token/ERC20/extensions/ERC20Burnable.sol";
import "@openzeppelin/contracts/security/ReentrancyGuard.sol";
import "@openzeppelin/contracts/access/Ownable.sol";

contract KrypteonToken is ERC20, ERC20Burnable, Ownable, ReentrancyGuard {
    uint256 public constant MAX_SUPPLY = 100_000_000 * 10**18; // 100M
    uint256 public constant LEARNING_REWARD = 50 * 10**18;
    uint256 public constant AUDIT_REWARD = 100 * 10**18;
    uint256 public constant CONTRIBUTION_REWARD = 200 * 10**18;
    uint256 public constant WELCOME_BONUS = 100 * 10**18;

    address public rewardWallet;

    mapping(address => uint256) public lastLearningCompletion;
    mapping(address => uint256) public learningCount;
    mapping(address => uint256) public auditCount;
    mapping(address => uint256) public contributionCount;
    mapping(address => bool) public hasClaimedWelcomeBonus;

    event LearningCompleted(address indexed user, uint256 reward, string module);
    event AuditSubmitted(address indexed user, uint256 reward, string contractHash);
    event ContributionMade(address indexed user, uint256 reward, string contributionType);
    event RewardsClaimed(address indexed user, uint256 totalReward);

    constructor(address _rewardWallet, uint256 initialSupply) 
    ERC20("Krypteon Token", "KPT")
    {
        require(initialSupply <= MAX_SUPPLY, "Initial > MAX");
        // deployer (msg.sender) is the owner automatically via Ownable's constructor
        rewardWallet = (_rewardWallet == address(0)) ? msg.sender : _rewardWallet;
        _mint(msg.sender, initialSupply); // mint initial supply to deployer/owner
    }


    function setRewardWallet(address _w) external onlyOwner {
        require(_w != address(0), "zero");
        rewardWallet = _w;
    }

    function _sendReward(address to, uint256 amount) internal {
        require(balanceOf(rewardWallet) >= amount, "insufficient reward wallet balance");
        _transfer(rewardWallet, to, amount);
    }

    function completeLearningModule(string memory moduleId) external nonReentrant {
        require(block.timestamp > lastLearningCompletion[msg.sender] + 1 hours, "Wait before next learning module");
        lastLearningCompletion[msg.sender] = block.timestamp;
        learningCount[msg.sender] += 1;

        _sendReward(msg.sender, LEARNING_REWARD);
        emit LearningCompleted(msg.sender, LEARNING_REWARD, moduleId);
    }

    function submitAudit(string memory contractHash) external nonReentrant {
        auditCount[msg.sender] += 1;
        _sendReward(msg.sender, AUDIT_REWARD);
        emit AuditSubmitted(msg.sender, AUDIT_REWARD, contractHash);
    }

    function makeContribution(string memory contributionType) external nonReentrant {
        contributionCount[msg.sender] += 1;
        _sendReward(msg.sender, CONTRIBUTION_REWARD);
        emit ContributionMade(msg.sender, CONTRIBUTION_REWARD, contributionType);
    }

    function claimWelcomeBonus() external nonReentrant {
        require(!hasClaimedWelcomeBonus[msg.sender], "Welcome bonus already claimed");
        hasClaimedWelcomeBonus[msg.sender] = true;
        _sendReward(msg.sender, WELCOME_BONUS);
    }

    function distributeRewards(address[] memory recipients, uint256[] memory amounts) external onlyOwner {
        require(recipients.length == amounts.length, "length mismatch");
        for (uint256 i = 0; i < recipients.length; ++i) {
            _sendReward(recipients[i], amounts[i]);
        }
    }

    function ownerMint(address to, uint256 amount) external onlyOwner {
        require(totalSupply() + amount <= MAX_SUPPLY, "cap exceeded");
        _mint(to, amount);
    }

    function getUserStats(address user) external view returns (
        uint256 _learningCount,
        uint256 _totalAudits,
        uint256 _totalContributions,
        uint256 _tokenBalance,
        uint256 _lastLearningTime
    ) {
        _learningCount = learningCount[user];
        _totalAudits = auditCount[user];
        _totalContributions = contributionCount[user];
        _tokenBalance = balanceOf(user);
        _lastLearningTime = lastLearningCompletion[user];
    }
}
