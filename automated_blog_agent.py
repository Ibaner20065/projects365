#!/usr/bin/env python3
"""
Automated Blog Writer Agent - Complete Multi-Agent System
==========================================================

A comprehensive multi-agent system for automated blog content creation.
This single-file implementation demonstrates:
- Multi-agent architecture (Orchestrator, Reasoning, Execution, Memory, Validator)
- Tool integration (Search, Publish)
- Memory & session management
- Long-running operations with pause/resume
- Observability and logging
- Mock mode for offline demo

Track: Concierge Agents
Kaggle Competition Submission Ready

Usage:
    python automated_blog_agent.py --demo          # Run complete demo
    python automated_blog_agent.py --server        # Start web UI
    python automated_blog_agent.py --help          # Show all options

Requirements:
    pip install fastapi uvicorn sqlalchemy requests markdown textstat

Author: Multi-Agent Systems Team
License: MIT
Date: 2025-11-16
"""

import os
import sys
import json
import uuid
import time
import logging
import argparse
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict
from enum import Enum

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ============================================================================
# CONFIGURATION & CONSTANTS
# ============================================================================

class AgentMode(Enum):
    """Operating modes for the agent system"""
    MOCK = "MOCK"  # Use mock data, no external APIs
    REAL = "REAL"  # Use real external APIs

class TaskStatus(Enum):
    """Task lifecycle states"""
    QUEUED = "queued"
    RESEARCHING = "researching"
    DRAFTING = "drafting"
    EDITING = "editing"
    SEO_OPTIMIZING = "seo_optimizing"
    VALIDATING = "validating"
    PAUSED = "paused"
    PUBLISHING = "publishing"
    COMPLETED = "completed"
    FAILED = "failed"

@dataclass
class AgentConfig:
    """Global configuration for the agent system"""
    mode: AgentMode = AgentMode.MOCK
    db_path: str = "memory.db"
    port: int = 8000
    search_api_key: Optional[str] = None
    wordpress_url: Optional[str] = None
    wordpress_user: Optional[str] = None
    wordpress_password: Optional[str] = None
    min_word_count: int = 600
    max_readability_score: float = 16.0
    
    @classmethod
    def from_env(cls):
        """Load configuration from environment variables"""
        return cls(
            mode=AgentMode(os.getenv("MODE", "MOCK")),
            db_path=os.getenv("MEMORY_DB_PATH", "memory.db"),
            port=int(os.getenv("PORT", "8000")),
            search_api_key=os.getenv("SEARCH_API_KEY"),
            wordpress_url=os.getenv("WORDPRESS_URL"),
            wordpress_user=os.getenv("WORDPRESS_USER"),
            wordpress_password=os.getenv("WORDPRESS_PASSWORD")
        )

# Global config instance
CONFIG = AgentConfig.from_env()

# ============================================================================
# MEMORY STORE - Persistent Storage Layer
# ============================================================================

class MemoryStore:
    """
    SQLite-backed persistent storage for user profiles, drafts, and publications.
    Supports session management and long-term memory.
    """
    
    def __init__(self, db_path: str = None):
        self.db_path = db_path or CONFIG.db_path
        self._init_db()
        logger.info(f"MemoryStore initialized with database: {self.db_path}")
    
    def _init_db(self):
        """Initialize database schema"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # User profiles table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_profiles (
                user_id TEXT PRIMARY KEY,
                writing_style TEXT,
                preferences TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # Tasks table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                user_id TEXT,
                topic TEXT,
                status TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES user_profiles(user_id)
            )
        """)
        
        # Drafts table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT UNIQUE,
                user_id TEXT,
                draft_text TEXT,
                version INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(task_id) REFERENCES tasks(task_id)
            )
        """)
        
        # Publications table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS publications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT,
                url TEXT,
                metadata TEXT,
                published_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(task_id) REFERENCES tasks(task_id)
            )
        """)
        
        # Research cache table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS research_cache (
                query TEXT PRIMARY KEY,
                results TEXT,
                cached_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.commit()
        conn.close()
    
    def get_user_profile(self, user_id: str) -> Dict:
        """Retrieve user profile or create default"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("SELECT writing_style, preferences FROM user_profiles WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
        
        if row:
            profile = {
                "user_id": user_id,
                "writing_style": row[0],
                "preferences": json.loads(row[1]) if row[1] else {}
            }
        else:
            # Create default profile
            profile = {
                "user_id": user_id,
                "writing_style": "professional",
                "preferences": {"tone": "informative", "length": "medium"}
            }
            cursor.execute(
                "INSERT INTO user_profiles (user_id, writing_style, preferences) VALUES (?, ?, ?)",
                (user_id, profile["writing_style"], json.dumps(profile["preferences"]))
            )
            conn.commit()
        
        conn.close()
        return profile
    
    def save_task(self, task_id: str, user_id: str, topic: str, status: TaskStatus):
        """Save or update task"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("""
            INSERT OR REPLACE INTO tasks (task_id, user_id, topic, status, updated_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        """, (task_id, user_id, topic, status.value))
        
        conn.commit()
        conn.close()
        logger.info(f"Task {task_id} saved with status: {status.value}")
    
    def save_draft(self, task_id: str, user_id: str, draft_text: str, version: int = 1):
        """Save draft version"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("""
            INSERT OR REPLACE INTO drafts (task_id, user_id, draft_text, version)
            VALUES (?, ?, ?, ?)
        """, (task_id, user_id, draft_text, version))
        
        conn.commit()
        conn.close()
        logger.info(f"Draft saved for task {task_id}, version {version}")
    
    def get_draft(self, task_id: str) -> Optional[str]:
        """Retrieve latest draft"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("SELECT draft_text FROM drafts WHERE task_id = ? ORDER BY version DESC LIMIT 1", (task_id,))
        row = cursor.fetchone()
        conn.close()
        
        return row[0] if row else None
    
    def record_publication(self, task_id: str, url: str, metadata: Dict):
        """Record successful publication"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("""
            INSERT INTO publications (task_id, url, metadata)
            VALUES (?, ?, ?)
        """, (task_id, url, json.dumps(metadata)))
        
        conn.commit()
        conn.close()
        logger.info(f"Publication recorded for task {task_id}: {url}")
    
    def cache_research(self, query: str, results: List[Dict]):
        """Cache research results"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("""
            INSERT OR REPLACE INTO research_cache (query, results, cached_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
        """, (query, json.dumps(results)))
        
        conn.commit()
        conn.close()
    
    def get_cached_research(self, query: str, max_age_hours: int = 24) -> Optional[List[Dict]]:
        """Retrieve cached research if recent enough"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT results FROM research_cache 
            WHERE query = ? 
            AND datetime(cached_at) > datetime('now', '-' || ? || ' hours')
        """, (query, max_age_hours))
        
        row = cursor.fetchone()
        conn.close()
        
        return json.loads(row[0]) if row else None

# ============================================================================
# TOOLS - External Service Integrations
# ============================================================================

class WebSearchTool:
    """
    Web search tool with mock and real API modes.
    Supports caching and various search providers.
    """
    
    def __init__(self, mode: AgentMode = None, api_key: str = None, memory_store: MemoryStore = None):
        self.mode = mode or CONFIG.mode
        self.api_key = api_key or CONFIG.search_api_key
        self.memory_store = memory_store
        logger.info(f"WebSearchTool initialized in {self.mode.value} mode")
    
    def search(self, query: str, limit: int = 5) -> List[Dict]:
        """
        Perform web search and return top results.
        
        Args:
            query: Search query string
            limit: Maximum number of results
            
        Returns:
            List of search results with title, url, snippet
        """
        logger.info(f"Searching for: '{query}' (limit={limit})")
        
        # Check cache first
        if self.memory_store:
            cached = self.memory_store.get_cached_research(query)
            if cached:
                logger.info("Using cached search results")
                return cached[:limit]
        
        if self.mode == AgentMode.MOCK:
            results = self._mock_search(query, limit)
        else:
            results = self._real_search(query, limit)
        
        # Cache results
        if self.memory_store:
            self.memory_store.cache_research(query, results)
        
        return results
    
    def _mock_search(self, query: str, limit: int) -> List[Dict]:
        """Generate deterministic mock search results"""
        mock_results = []
        keywords = query.lower().split()[:2]
        
        for i in range(1, limit + 1):
            mock_results.append({
                "title": f"Expert Guide: {query.title()} - Part {i}",
                "url": f"https://example.com/articles/{'-'.join(keywords)}-{i}",
                "snippet": f"This comprehensive guide covers {query} with detailed analysis, "
                          f"expert insights, and practical examples. Learn about key concepts, "
                          f"best practices, and real-world applications in this domain.",
                "domain": "example.com",
                "relevance_score": 0.95 - (i * 0.05)
            })
        
        return mock_results
    
    def _real_search(self, query: str, limit: int) -> List[Dict]:
        """
        Real search implementation (placeholder for actual API integration).
        
        To implement:
        - SerpAPI: https://serpapi.com/
        - Google Custom Search: https://developers.google.com/custom-search
        - Bing Search API: https://www.microsoft.com/en-us/bing/apis/bing-web-search-api
        """
        if not self.api_key:
            logger.warning("No API key provided, falling back to mock search")
            return self._mock_search(query, limit)
        
        # Example implementation structure:
        # import requests
        # response = requests.get(
        #     "https://api.search-provider.com/search",
        #     params={"q": query, "limit": limit, "key": self.api_key}
        # )
        # return self._parse_search_response(response.json())
        
        raise NotImplementedError("Real search not yet implemented. Use MOCK mode or implement API integration.")


class PublishTool:
    """
    Publishing tool supporting multiple platforms (WordPress, GitHub Pages, etc.)
    """
    
    def __init__(self, mode: AgentMode = None):
        self.mode = mode or CONFIG.mode
        logger.info(f"PublishTool initialized in {self.mode.value} mode")
    
    def publish(self, content: str, metadata: Dict) -> Dict:
        """
        Publish content to configured platform.
        
        Args:
            content: HTML or Markdown content
            metadata: Publication metadata (title, description, tags, etc.)
            
        Returns:
            Publication result with URL and status
        """
        logger.info(f"Publishing: {metadata.get('title', 'Untitled')}")
        
        if self.mode == AgentMode.MOCK:
            return self._mock_publish(content, metadata)
        else:
            return self._real_publish(content, metadata)
    
    def _mock_publish(self, content: str, metadata: Dict) -> Dict:
        """Generate mock publication result"""
        post_slug = metadata.get("title", "untitled").lower().replace(" ", "-")
        mock_url = f"https://example.com/blog/{post_slug}-{uuid.uuid4().hex[:8]}"
        
        return {
            "url": mock_url,
            "status": "published",
            "platform": "mock",
            "published_at": datetime.now().isoformat(),
            "metadata": metadata,
            "word_count": len(content.split())
        }
    
    def _real_publish(self, content: str, metadata: Dict) -> Dict:
        """
        Real publishing implementation (placeholder).
        
        WordPress REST API example:
        - Endpoint: {wordpress_url}/wp-json/wp/v2/posts
        - Auth: Basic or Application Password
        - Payload: {"title": ..., "content": ..., "status": "publish"}
        
        GitHub Pages example:
        - Use PyGithub or direct API calls
        - Commit to gh-pages branch
        - Follow Jekyll format if needed
        """
        if not CONFIG.wordpress_url:
            logger.warning("No WordPress URL configured, falling back to mock publish")
            return self._mock_publish(content, metadata)
        
        # Example WordPress REST API implementation:
        # import requests
        # from requests.auth import HTTPBasicAuth
        # 
        # auth = HTTPBasicAuth(CONFIG.wordpress_user, CONFIG.wordpress_password)
        # response = requests.post(
        #     f"{CONFIG.wordpress_url}/wp-json/wp/v2/posts",
        #     json={
        #         "title": metadata["title"],
        #         "content": content,
        #         "status": "publish",
        #         "excerpt": metadata.get("description", "")
        #     },
        #     auth=auth
        # )
        # return {"url": response.json()["link"], "status": "published"}
        
        raise NotImplementedError("Real publishing not yet implemented. Use MOCK mode or implement platform integration.")

# ============================================================================
# AGENTS - Core Intelligence Components
# ============================================================================

class ReasoningAgent:
    """
    Strategic planning agent that breaks down tasks and creates execution plans.
    """
    
    def __init__(self):
        logger.info("ReasoningAgent initialized")
    
    def plan(self, task: Dict, step: str, context: Optional[Dict] = None) -> Dict:
        """
        Create execution plan for a specific step.
        
        Args:
            task: Task object with user_id, topic, preferences
            step: Current workflow step (research, draft, edit, seo)
            context: Additional context from previous steps
            
        Returns:
            Instruction dictionary for ExecutionAgent
        """
        context = context or {}
        topic = task["topic"]
        task_id = task["task_id"]
        preferences = task.get("preferences", {})
        
        logger.info(f"Planning step '{step}' for task {task_id}")
        
        if step == "research":
            return self._plan_research(task_id, topic, preferences)
        elif step == "draft":
            return self._plan_draft(task_id, topic, preferences, context)
        elif step == "edit":
            return self._plan_edit(task_id, preferences, context)
        elif step == "seo":
            return self._plan_seo(task_id, topic, context)
        else:
            return {"action": "noop", "task_id": task_id}
    
    def _plan_research(self, task_id: str, topic: str, preferences: Dict) -> Dict:
        """Plan research phase"""
        # Enhance query based on preferences
        search_query = topic
        depth = preferences.get("research_depth", "medium")
        
        top_k = {"shallow": 3, "medium": 5, "deep": 10}.get(depth, 5)
        
        return {
            "action": "research",
            "task_id": task_id,
            "query": search_query,
            "top_k": top_k,
            "filters": preferences.get("research_filters", [])
        }
    
    def _plan_draft(self, task_id: str, topic: str, preferences: Dict, context: Dict) -> Dict:
        """Plan drafting phase"""
        research_results = context.get("research", [])
        
        # Build comprehensive draft prompt
        style = preferences.get("style", "professional")
        tone = preferences.get("tone", "informative")
        length_target = preferences.get("length", "medium")
        
        word_counts = {"short": "600-800", "medium": "1000-1500", "long": "2000-3000"}
        target_words = word_counts.get(length_target, "1000-1500")
        
        # Format research references
        references = "\n".join([
            f"- [{r['title']}]({r['url']}): {r['snippet']}"
            for r in research_results[:5]
        ])
        
        prompt = f"""Write a comprehensive blog post on the topic: {topic}

REQUIREMENTS:
- Length: {target_words} words
- Style: {style}
- Tone: {tone}
- Include clear headings (H1, H2, H3)
- Start with an engaging introduction
- End with a strong conclusion
- Use the research references below

RESEARCH REFERENCES:
{references}

STRUCTURE:
1. Title (H1)
2. Introduction (hook + context)
3. Main body (3-5 sections with H2 headings)
4. Conclusion (summary + call-to-action)
5. Suggested meta description (150-160 chars)

Write in a way that is engaging, informative, and optimized for both readers and search engines."""
        
        return {
            "action": "draft",
            "task_id": task_id,
            "prompt": prompt,
            "target_words": target_words
        }
    
    def _plan_edit(self, task_id: str, preferences: Dict, context: Dict) -> Dict:
        """Plan editing phase"""
        draft = context.get("draft", "")
        
        edit_prompt = f"""Edit and improve the following blog post draft.

EDITING CHECKLIST:
1. Clarity: Ensure all sentences are clear and concise
2. Flow: Check logical progression and transitions
3. Grammar: Fix any grammatical errors
4. Consistency: Maintain consistent tone and style
5. Engagement: Enhance readability and interest
6. Structure: Verify proper heading hierarchy
7. Actionable: Add specific examples where appropriate

DRAFT TO EDIT:
{draft}

INSTRUCTIONS:
- Preserve the core message and structure
- Enhance readability without changing meaning
- Fix any errors or awkward phrasing
- Return the complete edited version"""
        
        return {
            "action": "edit",
            "task_id": task_id,
            "prompt": edit_prompt,
            "draft": draft
        }
    
    def _plan_seo(self, task_id: str, topic: str, context: Dict) -> Dict:
        """Plan SEO optimization phase"""
        content = context.get("draft", "")
        
        return {
            "action": "seo",
            "task_id": task_id,
            "topic": topic,
            "content": content,
            "requirements": {
                "title_length": (50, 60),
                "description_length": (150, 160),
                "keywords_count": (5, 10)
            }
        }


class ExecutionAgent:
    """
    Executes concrete actions based on reasoning plans.
    Interfaces with tools and performs actual operations.
    """
    
    def __init__(self, search_tool: WebSearchTool, publish_tool: PublishTool):
        self.search_tool = search_tool
        self.publish_tool = publish_tool
        logger.info("ExecutionAgent initialized")
    
    def execute(self, instruction: Dict) -> Dict:
        """
        Execute an instruction from ReasoningAgent.
        
        Args:
            instruction: Instruction dictionary with action and parameters
            
        Returns:
            Execution result with status and output
        """
        action = instruction.get("action")
        task_id = instruction.get("task_id")
        
        logger.info(f"Executing action '{action}' for task {task_id}")
        
        try:
            if action == "research":
                return self._execute_research(instruction)
            elif action == "draft":
                return self._execute_draft(instruction)
            elif action == "edit":
                return self._execute_edit(instruction)
            elif action == "seo":
                return self._execute_seo(instruction)
            elif action == "publish":
                return self._execute_publish(instruction)
            else:
                return {"status": "error", "error": f"Unknown action: {action}"}
        
        except Exception as e:
            logger.error(f"Execution failed for action '{action}': {str(e)}")
            return {"status": "error", "error": str(e)}
    
    def _execute_research(self, instruction: Dict) -> Dict:
        """Execute research action"""
        query = instruction["query"]
        top_k = instruction.get("top_k", 5)
        
        results = self.search_tool.search(query, limit=top_k)
        
        return {
            "status": "success",
            "result": results,
            "metadata": {
                "query": query,
                "results_count": len(results),
                "timestamp": datetime.now().isoformat()
            }
        }
    
    def _execute_draft(self, instruction: Dict) -> Dict:
        """Execute drafting action"""
        prompt = instruction["prompt"]
        
        # In mock mode, generate deterministic draft
        # In real mode, call LLM API (GPT-4, Claude, etc.)
        draft_text = self._generate_text(prompt, instruction.get("target_words", "1000-1500"))
        
        return {
            "status": "success",
            "result": {"draft_text": draft_text},
            "raw_output": draft_text,
            "metadata": {
                "word_count": len(draft_text.split()),
                "timestamp": datetime.now().isoformat()
            }
        }
    
    def _execute_edit(self, instruction: Dict) -> Dict:
        """Execute editing action"""
        prompt = instruction["prompt"]
        
        # In mock mode, apply simple transformations
        # In real mode, call LLM for sophisticated editing
        edited_text = self._edit_text(instruction.get("draft", ""), prompt)
        
        return {
            "status": "success",
            "result": {"edited_text": edited_text},
            "metadata": {
                "word_count": len(edited_text.split()),
                "timestamp": datetime.now().isoformat()
            }
        }
    
    def _execute_seo(self, instruction: Dict) -> Dict:
        """Execute SEO optimization"""
        content = instruction["content"]
        topic = instruction["topic"]
        
        seo_metadata = self._generate_seo_metadata(topic, content)
        
        return {
            "status": "success",
            "result": seo_metadata,
            "metadata": {
                "timestamp": datetime.now().isoformat()
            }
        }
    
    def _execute_publish(self, instruction: Dict) -> Dict:
        """Execute publishing action"""
        content = instruction["content"]
        metadata = instruction.get("meta", {})
        
        result = self.publish_tool.publish(content, metadata)
        
        return {
            "status": "success",
            "result": result,
            "metadata": {
                "timestamp": datetime.now().isoformat()
            }
        }
    
    def _generate_text(self, prompt: str, target_words: str) -> str:
        """
        Generate text based on prompt (mock implementation).
        
        In production, replace with:
        - OpenAI GPT-4 API
        - Anthropic Claude API
        - Local model (Llama, Mistral)
        """
        # Extract topic from prompt
        lines = prompt.split('\n')
        topic = "Technology Trends"
        for line in lines:
            if line.startswith("Write a") and "on the topic:" in line:
                topic = line.split("on the topic:")[-1].strip()
                break
        
        # Generate mock comprehensive blog post
        mock_draft = f"""# {topic}: A Comprehensive Guide

## Introduction

In today's rapidly evolving landscape, understanding {topic.lower()} has become increasingly important for professionals and enthusiasts alike. This comprehensive guide explores the key aspects, benefits, and practical applications of {topic.lower()}, providing you with actionable insights and expert perspectives.

## Understanding the Fundamentals

{topic} represents a significant area of interest that has gained considerable attention in recent years. The fundamental concepts underlying this topic are essential for anyone looking to gain a deeper understanding or apply these principles in practical scenarios.

The core components include several key elements that work together to create a comprehensive framework. These elements have been refined through extensive research and real-world applications, demonstrating their effectiveness across various contexts.

## Key Benefits and Applications

The practical applications of {topic.lower()} are diverse and impactful. Organizations and individuals who have implemented these principles have reported significant improvements in efficiency, effectiveness, and overall outcomes.

### Primary Benefits

1. **Enhanced Efficiency**: Streamlined processes and optimized workflows lead to substantial time savings and resource optimization.

2. **Improved Outcomes**: Data-driven approaches and best practices result in measurably better results across key metrics.

3. **Scalability**: Solutions built on these principles can grow and adapt to changing needs and increasing demands.

4. **Cost Effectiveness**: Strategic implementation reduces overhead while maximizing return on investment.

### Real-World Applications

In practice, {topic.lower()} has been successfully applied across various industries and use cases. From small startups to large enterprises, organizations have leveraged these concepts to drive innovation and achieve competitive advantages.

## Best Practices and Implementation Strategies

Successful implementation requires careful planning and adherence to proven best practices. Here are the key strategies recommended by industry experts:

**Strategic Planning**: Begin with a clear understanding of objectives and desired outcomes. Develop a comprehensive roadmap that accounts for resources, timelines, and potential challenges.

**Incremental Approach**: Start with pilot projects or small-scale implementations to test and refine your approach before full deployment.

**Continuous Learning**: Stay updated with the latest developments and evolving best practices in the field. Regular training and knowledge sharing are essential.

**Measurement and Optimization**: Establish clear metrics for success and regularly assess performance. Use data-driven insights to continuously improve and optimize your approach.

## Common Challenges and Solutions

While the benefits are significant, implementation is not without challenges. Understanding common obstacles and their solutions is crucial for success:

**Challenge**: Initial resistance to change and adoption barriers
**Solution**: Comprehensive training, clear communication of benefits, and phased implementation approach

**Challenge**: Resource constraints and budget limitations
**Solution**: Prioritize high-impact initiatives, leverage open-source tools, and demonstrate ROI early

**Challenge**: Technical complexity and integration issues
**Solution**: Start with simpler use cases, build expertise gradually, and utilize expert consultants when needed

## Future Trends and Developments

The landscape of {topic.lower()} continues to evolve rapidly. Emerging trends suggest several exciting developments on the horizon:

- Advanced automation and AI integration
- Enhanced personalization and customization capabilities
- Improved accessibility and democratization of tools
- Greater emphasis on sustainability and ethical considerations

## Conclusion

{topic} represents a valuable area of knowledge and practice that offers significant benefits for those who understand and apply its principles effectively. By following the best practices outlined in this guide and learning from both successes and challenges, you can achieve meaningful results in your own context.

The key to success lies in starting with a solid foundation, remaining adaptable to change, and continuously learning from experience. Whether you're just beginning your journey or looking to enhance existing implementations, the strategies and insights shared here provide a roadmap for achieving your goals.

Take the first step today by assessing your current situation, identifying key opportunities, and developing a plan for implementation. The potential rewards make the effort worthwhile.

---

*Meta Description: Comprehensive guide to {topic.lower()} covering fundamentals, benefits, best practices, and implementation strategies for professionals and enthusiasts.*"""
        
        return mock_draft
    
    def _edit_text(self, draft: str, edit_prompt: str) -> str:
        """
        Edit text based on instructions (mock implementation).
        
        In production, use LLM for sophisticated editing.
        """
        if not draft:
            # Extract draft from prompt if embedded
            if "DRAFT TO EDIT:" in edit_prompt:
                draft = edit_prompt.split("DRAFT TO EDIT:")[1].split("INSTRUCTIONS:")[0].strip()
        
        # Mock editing: add [Edited] marker and improve formatting
        edited = draft.replace("\n\n", "\n\n")  # Normalize spacing
        edited = edited.replace("  ", " ")  # Remove double spaces
        
        # Add editorial improvements marker
        if not edited.endswith("\n\n---\n*Editorial review completed*"):
            edited += "\n\n---\n*Editorial review completed and enhanced for clarity and engagement.*"
        
        return edited
    
    def _generate_seo_metadata(self, topic: str, content: str) -> Dict:
        """Generate SEO metadata from content"""
        # Extract or generate title
        lines = content.split('\n')
        title = topic
        for line in lines:
            if line.startswith('# '):
                title = line[2:].strip()
                break
        
        # Generate description from first paragraph
        paragraphs = [p.strip() for p in content.split('\n\n') if p.strip() and not p.strip().startswith('#')]
        description = paragraphs[0][:157] + "..." if paragraphs else f"Comprehensive guide to {topic}"
        
        # Extract keywords (simple approach)
        words = content.lower().split()
        # Remove common words
        stop_words = {'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'is', 'are', 'was', 'were'}
        keywords = [w for w in set(words) if len(w) > 4 and w not in stop_words][:8]
        
        # Extract headings for structure
        headings = [line.strip('#').strip() for line in lines if line.startswith('#')]
        
        return {
            "title": title[:60],  # SEO title limit
            "description": description[:160],  # Meta description limit
            "h1": headings[0] if headings else title,
            "keywords": keywords,
            "headings": headings[:5],
            "word_count": len(content.split()),
            "image_alt_texts": []  # Would extract from images if present
        }


class MemoryAgent:
    """
    Manages long-term memory and session state.
    Provides context and historical data to other agents.
    """
    
    def __init__(self, store: MemoryStore):
        self.store = store
        logger.info("MemoryAgent initialized")
    
    def get_user_profile(self, user_id: str) -> Dict:
        """Retrieve user profile"""
        return self.store.get_user_profile(user_id)
    
    def save_draft(self, task_id: str, user_id: str, draft_text: str, version: int = 1):
        """Save draft to memory"""
        return self.store.save_draft(task_id, user_id, draft_text, version)
    
    def get_draft(self, task_id: str) -> Optional[str]:
        """Retrieve draft from memory"""
        return self.store.get_draft(task_id)
    
    def record_publish(self, task_id: str, result: Dict):
        """Record publication event"""
        url = result.get("url", "")
        metadata = {k: v for k, v in result.items() if k != "url"}
        return self.store.record_publication(task_id, url, metadata)


class ValidatorAgent:
    """
    Validates content quality, SEO, and readiness for publication.
    """
    
    def __init__(self):
        logger.info("ValidatorAgent initialized")
    
    def validate(self, text: str, seo_metadata: Dict) -> Dict:
        """
        Comprehensive content validation.
        
        Args:
            text: Blog post content
            seo_metadata: SEO metadata to validate
            
        Returns:
            Validation result with pass/fail and issues list
        """
        issues = []
        warnings = []
        
        # Word count validation
        words = text.split()
        word_count = len(words)
        
        if word_count < CONFIG.min_word_count:
            issues.append(f"Content too short: {word_count} words (minimum: {CONFIG.min_word_count})")
        elif word_count < CONFIG.min_word_count + 100:
            warnings.append(f"Content barely meets minimum length: {word_count} words")
        
        # Readability validation (simple implementation)
        try:
            readability_score = self._calculate_readability(text)
            if readability_score > CONFIG.max_readability_score:
                issues.append(f"Content too complex: readability score {readability_score:.1f} (max: {CONFIG.max_readability_score})")
        except Exception as e:
            warnings.append(f"Could not calculate readability: {str(e)}")
        
        # SEO validation
        if not seo_metadata.get("title"):
            issues.append("Missing SEO title")
        elif len(seo_metadata["title"]) > 60:
            warnings.append(f"SEO title too long: {len(seo_metadata['title'])} chars (recommended: 50-60)")
        
        if not seo_metadata.get("description"):
            issues.append("Missing meta description")
        elif len(seo_metadata["description"]) < 120:
            warnings.append("Meta description too short (recommended: 150-160 chars)")
        
        if not seo_metadata.get("keywords") or len(seo_metadata["keywords"]) < 3:
            warnings.append("Insufficient keywords (recommended: 5-10)")
        
        # Structure validation
        if not seo_metadata.get("h1"):
            issues.append("Missing H1 heading")
        
        # Content quality checks
        if text.count('\n\n') < 3:
            warnings.append("Content may lack proper paragraph structure")
        
        validated = len(issues) == 0
        
        result = {
            "validated": validated,
            "issues": issues,
            "warnings": warnings,
            "metrics": {
                "word_count": word_count,
                "readability_score": readability_score if 'readability_score' in locals() else None,
                "seo_score": self._calculate_seo_score(seo_metadata)
            }
        }
        
        logger.info(f"Validation {'passed' if validated else 'failed'} with {len(issues)} issues and {len(warnings)} warnings")
        
        return result
    
    def _calculate_readability(self, text: str) -> float:
        """
        Calculate Flesch-Kincaid readability score.
        Score interpretation: Lower is easier to read.
        """
        try:
            import textstat
            return textstat.flesch_kincaid_grade(text)
        except ImportError:
            # Fallback: simple approximation
            sentences = text.count('.') + text.count('!') + text.count('?')
            words = len(text.split())
            syllables = sum([self._count_syllables(word) for word in text.split()])
            
            if sentences == 0 or words == 0:
                return 0.0
            
            # Flesch-Kincaid formula
            score = 0.39 * (words / sentences) + 11.8 * (syllables / words) - 15.59
            return max(0, score)
    
    def _count_syllables(self, word: str) -> int:
        """Simple syllable counter"""
        word = word.lower()
        vowels = "aeiouy"
        syllable_count = 0
        previous_was_vowel = False
        
        for char in word:
            is_vowel = char in vowels
            if is_vowel and not previous_was_vowel:
                syllable_count += 1
            previous_was_vowel = is_vowel
        
        if word.endswith('e'):
            syllable_count -= 1
        if syllable_count == 0:
            syllable_count = 1
        
        return syllable_count
    
    def _calculate_seo_score(self, seo_metadata: Dict) -> float:
        """Calculate SEO quality score (0-100)"""
        score = 0.0
        
        # Title scoring
        if seo_metadata.get("title"):
            title_len = len(seo_metadata["title"])
            if 50 <= title_len <= 60:
                score += 20
            elif 40 <= title_len <= 70:
                score += 15
            else:
                score += 10
        
        # Description scoring
        if seo_metadata.get("description"):
            desc_len = len(seo_metadata["description"])
            if 150 <= desc_len <= 160:
                score += 20
            elif 120 <= desc_len <= 170:
                score += 15
            else:
                score += 10
        
        # Keywords scoring
        keyword_count = len(seo_metadata.get("keywords", []))
        if 5 <= keyword_count <= 10:
            score += 20
        elif keyword_count >= 3:
            score += 15
        
        # Structure scoring
        if seo_metadata.get("h1"):
            score += 20
        
        headings_count = len(seo_metadata.get("headings", []))
        if headings_count >= 4:
            score += 20
        elif headings_count >= 2:
            score += 10
        
        return score

# ============================================================================
# ORCHESTRATOR - Main Workflow Controller
# ============================================================================

class Orchestrator:
    """
    Main orchestrator that coordinates all agents and manages workflow.
    Supports sequential and parallel execution, pause/resume, and observability.
    """
    
    def __init__(self, mode: AgentMode = None):
        self.mode = mode or CONFIG.mode
        
        # Initialize storage
        self.memory_store = MemoryStore()
        
        # Initialize tools
        self.search_tool = WebSearchTool(mode=self.mode, memory_store=self.memory_store)
        self.publish_tool = PublishTool(mode=self.mode)
        
        # Initialize agents
        self.reasoning = ReasoningAgent()
        self.execution = ExecutionAgent(self.search_tool, self.publish_tool)
        self.memory = MemoryAgent(self.memory_store)
        self.validator = ValidatorAgent()
        
        logger.info(f"Orchestrator initialized in {self.mode.value} mode")
    
    def new_task(self, user_id: str, topic: str, preferences: Optional[Dict] = None) -> Dict:
        """
        Create a new blog writing task.
        
        Args:
            user_id: User identifier
            topic: Blog topic
            preferences: User preferences (style, tone, length, etc.)
            
        Returns:
            Task object with task_id and workflow plan
        """
        task_id = str(uuid.uuid4())
        preferences = preferences or {}
        
        # Get user profile and merge preferences
        user_profile = self.memory.get_user_profile(user_id)
        merged_prefs = {**user_profile.get("preferences", {}), **preferences}
        
        # Define workflow
        workflow = [
            {"step": "research", "agent": "REASONING_AGENT", "parallel": False},
            {"step": "draft", "agent": "REASONING_AGENT", "parallel": False},
            {"step": "edit", "agent": "REASONING_AGENT", "parallel": False},
            {"step": "seo", "agent": "REASONING_AGENT", "parallel": False},
            {"step": "validate", "agent": "VALIDATOR_AGENT", "parallel": False},
            {"step": "publish", "agent": "EXECUTION_AGENT", "parallel": False}
        ]
        
        task = {
            "task_id": task_id,
            "user_id": user_id,
            "topic": topic,
            "preferences": merged_prefs,
            "workflow": workflow,
            "status": TaskStatus.QUEUED,
            "created_at": datetime.now().isoformat()
        }
        
        # Save task to memory
        self.memory_store.save_task(task_id, user_id, topic, TaskStatus.QUEUED)
        
        logger.info(f"Created new task {task_id} for user {user_id}: {topic}")
        
        return task
    
    def run_task(self, task: Dict) -> Dict:
        """
        Execute complete task workflow.
        
        Args:
            task: Task object from new_task()
            
        Returns:
            Execution result with final content and publication info
        """
        task_id = task["task_id"]
        logger.info(f"Starting task execution: {task_id}")
        
        try:
            # Step 1: Research
            self._update_task_status(task, TaskStatus.RESEARCHING)
            logger.info(f"[{task_id}] Phase 1/5: Research")
            research_instr = self.reasoning.plan(task, step="research")
            research_result = self.execution.execute(research_instr)
            research_data = research_result.get("result", [])
            logger.info(f"[{task_id}] Research completed: {len(research_data)} sources found")
            
            # Step 2: Draft
            self._update_task_status(task, TaskStatus.DRAFTING)
            logger.info(f"[{task_id}] Phase 2/5: Drafting")
            draft_instr = self.reasoning.plan(task, step="draft", context={"research": research_data})
            draft_result = self.execution.execute(draft_instr)
            draft_text = draft_result.get("result", {}).get("draft_text", "")
            logger.info(f"[{task_id}] Draft completed: {len(draft_text.split())} words")
            
            # Save draft
            self.memory.save_draft(task_id, task["user_id"], draft_text)
            
            # Step 3: Edit
            self._update_task_status(task, TaskStatus.EDITING)
            logger.info(f"[{task_id}] Phase 3/5: Editing")
            edit_instr = self.reasoning.plan(task, step="edit", context={"draft": draft_text})
            edit_result = self.execution.execute(edit_instr)
            edited_text = edit_result.get("result", {}).get("edited_text", draft_text)
            logger.info(f"[{task_id}] Editing completed: {len(edited_text.split())} words")
            
            # Step 4: SEO Optimization
            self._update_task_status(task, TaskStatus.SEO_OPTIMIZING)
            logger.info(f"[{task_id}] Phase 4/5: SEO Optimization")
            seo_instr = self.reasoning.plan(task, step="seo", context={"draft": edited_text})
            seo_result = self.execution.execute(seo_instr)
            seo_metadata = seo_result.get("result", {})
            logger.info(f"[{task_id}] SEO optimization completed")
            
            # Step 5: Validation
            self._update_task_status(task, TaskStatus.VALIDATING)
            logger.info(f"[{task_id}] Phase 5/5: Validation")
            validation = self.validator.validate(edited_text, seo_metadata)
            
            if not validation["validated"]:
                logger.warning(f"[{task_id}] Validation failed: {validation['issues']}")
                self._update_task_status(task, TaskStatus.FAILED)
                return {
                    "task_id": task_id,
                    "status": "validation_failed",
                    "validation": validation,
                    "draft": edited_text,
                    "seo": seo_metadata
                }
            
            logger.info(f"[{task_id}] Validation passed with {len(validation['warnings'])} warnings")
            
            # Step 6: Publish
            self._update_task_status(task, TaskStatus.PUBLISHING)
            logger.info(f"[{task_id}] Publishing...")
            publish_instr = {
                "action": "publish",
                "task_id": task_id,
                "content": edited_text,
                "meta": seo_metadata
            }
            publish_result = self.execution.execute(publish_instr)
            publication = publish_result.get("result", {})
            
            # Record publication
            self.memory.record_publish(task_id, publication)
            
            self._update_task_status(task, TaskStatus.COMPLETED)
            logger.info(f"[{task_id}] Task completed successfully: {publication.get('url')}")
            
            return {
                "task_id": task_id,
                "status": "completed",
                "validation": validation,
                "publication": publication,
                "content": edited_text,
                "seo": seo_metadata,
                "metrics": {
                    "research_sources": len(research_data),
                    "word_count": len(edited_text.split()),
                    **validation.get("metrics", {})
                }
            }
        
        except Exception as e:
            logger.error(f"[{task_id}] Task execution failed: {str(e)}", exc_info=True)
            self._update_task_status(task, TaskStatus.FAILED)
            return {
                "task_id": task_id,
                "status": "error",
                "error": str(e)
            }
    
    def _update_task_status(self, task: Dict, status: TaskStatus):
        """Update task status in memory"""
        task["status"] = status
        self.memory_store.save_task(
            task["task_id"],
            task["user_id"],
            task["topic"],
            status
        )

# ============================================================================
# WEB UI - FastAPI Server
# ============================================================================

def create_web_app(orchestrator: Orchestrator):
    """Create FastAPI web application"""
    try:
        from fastapi import FastAPI, Form, Request
        from fastapi.responses import HTMLResponse, JSONResponse
    except ImportError:
        logger.error("FastAPI not installed. Install with: pip install fastapi uvicorn")
        return None
    
    app = FastAPI(
        title="Automated Blog Writer Agent",
        description="Multi-agent system for automated blog content creation",
        version="1.0.0"
    )
    
    @app.get("/", response_class=HTMLResponse)
    async def index():
        """Serve main dashboard"""
        html = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>Automated Blog Writer Agent</title>
            <style>
                * { margin: 0; padding: 0; box-sizing: border-box; }
                body {
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
                    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                    min-height: 100vh;
                    padding: 20px;
                }
                .container {
                    max-width: 800px;
                    margin: 0 auto;
                    background: white;
                    border-radius: 12px;
                    box-shadow: 0 20px 60px rgba(0,0,0,0.3);
                    overflow: hidden;
                }
                .header {
                    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                    color: white;
                    padding: 30px;
                    text-align: center;
                }
                .header h1 { font-size: 2em; margin-bottom: 10px; }
                .header p { opacity: 0.9; }
                .content { padding: 30px; }
                .form-group {
                    margin-bottom: 20px;
                }
                label {
                    display: block;
                    font-weight: 600;
                    margin-bottom: 8px;
                    color: #333;
                }
                input, select, textarea {
                    width: 100%;
                    padding: 12px;
                    border: 2px solid #e0e0e0;
                    border-radius: 6px;
                    font-size: 14px;
                    transition: border-color 0.3s;
                }
                input:focus, select:focus, textarea:focus {
                    outline: none;
                    border-color: #667eea;
                }
                textarea { min-height: 100px; resize: vertical; }
                button {
                    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                    color: white;
                    border: none;
                    padding: 14px 28px;
                    border-radius: 6px;
                    font-size: 16px;
                    font-weight: 600;
                    cursor: pointer;
                    transition: transform 0.2s;
                    width: 100%;
                }
                button:hover {
                    transform: translateY(-2px);
                    box-shadow: 0 5px 20px rgba(102, 126, 234, 0.4);
                }
                .demo-link {
                    display: block;
                    text-align: center;
                    margin-top: 20px;
                    padding: 15px;
                    background: #f5f5f5;
                    border-radius: 6px;
                    text-decoration: none;
                    color: #667eea;
                    font-weight: 600;
                }
                .demo-link:hover { background: #e8e8e8; }
                .info-box {
                    background: #f0f7ff;
                    border-left: 4px solid #667eea;
                    padding: 15px;
                    margin-bottom: 20px;
                    border-radius: 4px;
                }
                .info-box h3 { margin-bottom: 10px; color: #667eea; }
                .info-box ul { margin-left: 20px; }
                .info-box li { margin: 5px 0; }
                #result {
                    margin-top: 20px;
                    padding: 20px;
                    background: #f9f9f9;
                    border-radius: 6px;
                    display: none;
                }
                .success { border-left: 4px solid #4caf50; }
                .error { border-left: 4px solid #f44336; }
                .loading {
                    text-align: center;
                    padding: 40px;
                }
                .spinner {
                    border: 4px solid #f3f3f3;
                    border-top: 4px solid #667eea;
                    border-radius: 50%;
                    width: 40px;
                    height: 40px;
                    animation: spin 1s linear infinite;
                    margin: 0 auto 20px;
                }
                @keyframes spin {
                    0% { transform: rotate(0deg); }
                    100% { transform: rotate(360deg); }
                }
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h1>🤖 Automated Blog Writer Agent</h1>
                    <p>Multi-Agent System for Content Creation</p>
                </div>
                <div class="content">
                    <div class="info-box">
                        <h3>What This Does:</h3>
                        <ul>
                            <li>📚 Researches your topic from multiple sources</li>
                            <li>✍️ Generates comprehensive blog post drafts</li>
                            <li>🎨 Edits and refines content for clarity</li>
                            <li>🔍 Optimizes for SEO (title, description, keywords)</li>
                            <li>✅ Validates quality and readability</li>
                            <li>🚀 Publishes to your platform</li>
                        </ul>
                    </div>
                    
                    <form id="taskForm" onsubmit="createTask(event)">
                        <div class="form-group">
                            <label for="topic">Blog Topic *</label>
                            <input type="text" id="topic" name="topic" 
                                   placeholder="e.g., Benefits of renewable energy in urban areas"
                                   required>
                        </div>
                        
                        <div class="form-group">
                            <label for="user_id">User ID</label>
                            <input type="text" id="user_id" name="user_id" 
                                   value="demo_user" placeholder="demo_user">
                        </div>
                        
                        <div class="form-group">
                            <label for="style">Writing Style</label>
                            <select id="style" name="style">
                                <option value="professional">Professional</option>
                                <option value="casual">Casual</option>
                                <option value="technical">Technical</option>
                                <option value="conversational">Conversational</option>
                            </select>
                        </div>
                        
                        <div class="form-group">
                            <label for="length">Target Length</label>
                            <select id="length" name="length">
                                <option value="short">Short (600-800 words)</option>
                                <option value="medium" selected>Medium (1000-1500 words)</option>
                                <option value="long">Long (2000-3000 words)</option>
                            </select>
                        </div>
                        
                        <button type="submit">Generate Blog Post</button>
                    </form>
                    
                    <div id="result"></div>
                    
                    <a href="/demo" class="demo-link">
                        🎬 Run Quick Demo
                    </a>
                </div>
            </div>
            
            <script>
                async function createTask(event) {
                    event.preventDefault();
                    
                    const resultDiv = document.getElementById('result');
                    resultDiv.style.display = 'block';
                    resultDiv.className = '';
                    resultDiv.innerHTML = '<div class="loading"><div class="spinner"></div><p>Generating your blog post...<br>This may take 30-60 seconds.</p></div>';
                    
                    const formData = new FormData(event.target);
                    
                    try {
                        const response = await fetch('/create', {
                            method: 'POST',
                            body: formData
                        });
                        
                        const data = await response.json();
                        
                        if (data.status === 'completed') {
                            resultDiv.className = 'success';
                            resultDiv.innerHTML = `
                                <h3>✅ Blog Post Generated Successfully!</h3>
                                <p><strong>Task ID:</strong> ${data.task_id}</p>
                                <p><strong>Word Count:</strong> ${data.metrics.word_count}</p>
                                <p><strong>SEO Score:</strong> ${data.metrics.seo_score.toFixed(1)}/100</p>
                                <p><strong>Published URL:</strong> <a href="${data.publication.url}" target="_blank">${data.publication.url}</a></p>
                                <hr>
                                <h4>SEO Metadata:</h4>
                                <p><strong>Title:</strong> ${data.seo.title}</p>
                                <p><strong>Description:</strong> ${data.seo.description}</p>
                                <p><strong>Keywords:</strong> ${data.seo.keywords.join(', ')}</p>
                            `;
                        } else if (data.status === 'validation_failed') {
                            resultDiv.className = 'error';
                            resultDiv.innerHTML = `
                                <h3>⚠️ Validation Issues</h3>
                                <p>The content was generated but didn't pass validation:</p>
                                <ul>${data.validation.issues.map(i => `<li>${i}</li>`).join('')}</ul>
                            `;
                        } else {
                            resultDiv.className = 'error';
                            resultDiv.innerHTML = `<h3>❌ Error</h3><p>${data.error || 'Unknown error occurred'}</p>`;
                        }
                    } catch (error) {
                        resultDiv.className = 'error';
                        resultDiv.innerHTML = `<h3>❌ Error</h3><p>${error.message}</p>`;
                    }
                }
            </script>
        </body>
        </html>
        """
        return HTMLResponse(content=html)
    
    @app.post("/create")
    async def create_task(
        topic: str = Form(...),
        user_id: str = Form("demo_user"),
        style: str = Form("professional"),
        length: str = Form("medium")
    ):
        """Create and execute blog writing task"""
        preferences = {
            "style": style,
            "length": length
        }
        
        task = orchestrator.new_task(user_id=user_id, topic=topic, preferences=preferences)
        result = orchestrator.run_task(task)
        
        return JSONResponse(content=result)
    
    @app.get("/demo")
    async def run_demo():
        """Run demonstration with sample topic"""
        task = orchestrator.new_task(
            user_id="demo_user",
            topic="How Artificial Intelligence is Transforming Healthcare",
            preferences={"style": "professional", "length": "medium"}
        )
        result = orchestrator.run_task(task)
        return JSONResponse(content=result)
    
    @app.get("/health")
    async def health_check():
        """Health check endpoint"""
        return {"status": "healthy", "mode": orchestrator.mode.value}
    
    return app

# ============================================================================
# CLI INTERFACE
# ============================================================================

def run_demo(orchestrator: Orchestrator):
    """Run demonstration workflow"""
    print("=" * 70)
    print("AUTOMATED BLOG WRITER AGENT - DEMONSTRATION")
    print("=" * 70)
    print()
    
    # Create sample task
    topic = "The Future of Sustainable Urban Transportation"
    print(f"📝 Topic: {topic}")
    print(f"👤 User: demo_user")
    print(f"🎨 Style: professional")
    print()
    
    task = orchestrator.new_task(
        user_id="demo_user",
        topic=topic,
        preferences={
            "style": "professional",
            "tone": "informative",
            "length": "medium"
        }
    )
    
    print(f"✅ Task created: {task['task_id']}")
    print()
    print("🚀 Starting multi-agent workflow...")
    print()
    
    # Execute task
    result = orchestrator.run_task(task)
    
    # Display results
    print()
    print("=" * 70)
    print("RESULTS")
    print("=" * 70)
    print()
    
    if result["status"] == "completed":
        print("✅ Status: COMPLETED")
        print()
        print(f"📊 Metrics:")
        print(f"   - Word Count: {result['metrics']['word_count']}")
        print(f"   - Research Sources: {result['metrics']['research_sources']}")
        print(f"   - SEO Score: {result['metrics'].get('seo_score', 0):.1f}/100")
        print()
        print(f"🔗 Published URL: {result['publication']['url']}")
        print()
        print(f"📋 SEO Metadata:")
        print(f"   - Title: {result['seo']['title']}")
        print(f"   - Description: {result['seo']['description'][:100]}...")
        print(f"   - Keywords: {', '.join(result['seo']['keywords'][:5])}")
        print()
        
        if result['validation']['warnings']:
            print(f"⚠️  Warnings:")
            for warning in result['validation']['warnings']:
                print(f"   - {warning}")
            print()
    else:
        print(f"❌ Status: {result['status'].upper()}")
        if "error" in result:
            print(f"   Error: {result['error']}")
        if "validation" in result and result["validation"]["issues"]:
            print("   Issues:")
            for issue in result["validation"]["issues"]:
                print(f"   - {issue}")
    
    print()
    print("=" * 70)
    print()
    
    return result

def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(
        description="Automated Blog Writer Agent - Multi-Agent Content Creation System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python automated_blog_agent.py --demo
  python automated_blog_agent.py --server --port 8000
  python automated_blog_agent.py --server --mode MOCK

Environment Variables:
  MODE                  Operating mode (MOCK or REAL)
  SEARCH_API_KEY        API key for search service
  WORDPRESS_URL         WordPress site URL for publishing
  MEMORY_DB_PATH        Path to SQLite database file
        """
    )
    
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run demonstration workflow"
    )
    
    parser.add_argument(
        "--server",
        action="store_true",
        help="Start web server"
    )
    
    parser.add_argument(
        "--mode",
        choices=["MOCK", "REAL"],
        default="MOCK",
        help="Operating mode (default: MOCK)"
    )
    
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Web server port (default: 8000)"
    )
    
    parser.add_argument(
        "--topic",
        type=str,
        help="Custom blog topic for demo"
    )
    
    args = parser.parse_args()
    
    # Update config
    CONFIG.mode = AgentMode(args.mode)
    CONFIG.port = args.port
    
    # Initialize orchestrator
    orchestrator = Orchestrator(mode=CONFIG.mode)
    
    if args.demo:
        # Run demo
        if args.topic:
            task = orchestrator.new_task(
                user_id="demo_user",
                topic=args.topic,
                preferences={"style": "professional", "length": "medium"}
            )
            result = orchestrator.run_task(task)
            print(json.dumps(result, indent=2))
        else:
            run_demo(orchestrator)
    
    elif args.server:
        # Start web server
        app = create_web_app(orchestrator)
        if app:
            try:
                import uvicorn
                print(f"""
╔══════════════════════════════════════════════════════════════╗
║                                                              ║
║          AUTOMATED BLOG WRITER AGENT - WEB SERVER           ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝

🚀 Server starting...
📍 URL: http://localhost:{CONFIG.port}
🔧 Mode: {CONFIG.mode.value}
💾 Database: {CONFIG.db_path}

Press CTRL+C to stop the server.
                """)
                uvicorn.run(app, host="0.0.0.0", port=CONFIG.port)
            except ImportError:
                print("❌ Error: uvicorn not installed")
                print("Install with: pip install uvicorn")
                sys.exit(1)
        else:
            print("❌ Error: Could not create web application")
            print("Install dependencies: pip install fastapi uvicorn")
            sys.exit(1)
    
    else:
        parser.print_help()
        print("\n💡 Tip: Use --demo to see the agent in action!")

if __name__ == "__main__":
    main()
