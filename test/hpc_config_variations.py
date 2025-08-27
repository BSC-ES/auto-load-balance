#!/shared/earth/easybuild/rocky/8.4/x86_64/software/ESMValTool/2.11.0/bin/python

import random

def generate_variations_1(top_config_nprocs, min_step, num_variations):
    n = len(top_config_nprocs)
    if n < 2:
        return []
    total_procs = sum(top_config_nprocs)
    variations = set()
    original = tuple(top_config_nprocs)
    attempts = 0
    max_attempts = 1000
    max_k_limit = 3
    while len(variations) < num_variations and attempts < max_attempts:
        attempts += 1
        config = list(top_config_nprocs)
        cum_deltas = [0] * n
        inner_attempts = 0
        max_inner = 50
        while any(d == 0 for d in cum_deltas) and inner_attempts < max_inner:
            inner_attempts += 1
            i = random.randrange(n)
            j = random.randrange(n)
            while j == i:
                j = random.randrange(n)
            max_k_possible = (config[j] - 1) // min_step
            max_k = min(max_k_limit, max_k_possible)
            if max_k < 1:
                continue
            k = random.randint(1, max_k)
            delta = k * min_step
            config[i] += delta
            config[j] -= delta
            cum_deltas[i] += delta
            cum_deltas[j] -= delta
        if all(d != 0 for d in cum_deltas):
            tup = tuple(config)
            if tup != original:
                variations.add(tup)
    return [list(t) for t in variations]

def generate_variations_2(nprocs, min_step = 28, num_variations = 5):
        """
        Generates five variations of a processor load distribution, maintaining the total sum.

        The first variation is the original load distribution. The next four variations modify
        at least half of the components by at least min_step processes, using randomized adjustments
        to stay close to min_step. Variations ensure fairness by avoiding significant
        decompensation, work in the integer domain, and prevent duplicates. The function
        is adaptable to any input vector size >= 2.
        
        Args:
            nprocs (list): List of integers representing processor loads.
            min_step (int): Minimum change in load for variations.
            num_variations (int): Number of variations to generate (members in Autosubmit).

        Returns:
            list: List of five load distribution variations, each preserving the total sum.
        """
        variations = [nprocs[:]]
        seen = {tuple(nprocs)}
        n = len(nprocs)
        original_sum = sum(nprocs)
        
        if n < 2:
            return variations
        
        while len(variations) < num_variations:
            var = nprocs[:]
            num_to_modify = max(2, (n + 1) // 2)  # At least half of components
            indices = list(range(n))
            random.shuffle(indices)
            selected = indices[:num_to_modify]
            
            # Split into two groups: one to decrease, one to increase
            num_decrease = num_to_modify // 2
            num_increase = num_to_modify - num_decrease
            if num_decrease != num_increase:
                continue  # Ensure equal number of increases and decreases to preserve sum
            
            decrease_indices = selected[:num_decrease]
            increase_indices = selected[num_decrease:]
            
            # Choose delta
            # delta = random.randint(min_step, min_step + max(1, min_step // 5))
            # delta = random.randint(min_step, 2*min_step)
            delta = random.randint(min_step, min_step + min_step // n)
            print(delta)
            
            # Check if we can decrease without going negative
            can_decrease = all(var[j] >= delta for j in decrease_indices)
            if not can_decrease:
                continue
            
            # Apply changes: decrease some, increase others
            for j in decrease_indices:
                var[j] -= delta
            for j in increase_indices:
                var[j] += delta
                
            # Verify sum and uniqueness
            if sum(var) == original_sum and tuple(var) not in seen:
                seen.add(tuple(var))
                variations.append(var[:])
                
        return variations

def generate_variations_3(nprocs, min_step=28, num_variations=5):
    """
    Generates variations of a processor load distribution, maintaining the total sum.
    Each variation differs from others by at least min_step in at least one component.

    Args:
        nprocs (list): List of integers representing processor loads.
        min_step (int): Minimum change in load for variations and between variations.
        num_variations (int): Number of variations to generate.

    Returns:
        list: List of load distribution variations, each preserving the total sum.
    """
    variations = [nprocs[:]]
    seen = {tuple(nprocs)}
    n = len(nprocs)
    original_sum = sum(nprocs)
    
    if n < 2:
        return variations
    
    def is_valid_variation(var, variations, min_step):
        """Check if var differs from all variations by at least min_step in at least one component."""
        for other_var in variations:
            if not any(abs(var[i] - other_var[i]) >= min_step for i in range(len(var))):
                return False
        return True
    
    attempts = 0
    max_attempts = 1000  # Prevent infinite loops
    
    while len(variations) < num_variations and attempts < max_attempts:
        if attempts >= max_attempts: print("Max attempts reached, stopping generation.")
        var = nprocs[:]
        num_to_modify = max(2, (n + 1) // 2)  # At least half of components
        indices = list(range(n))
        random.shuffle(indices)
        selected = indices[:num_to_modify]
        
        # Split into two groups: one to decrease, one to increase
        num_decrease = num_to_modify // 2
        num_increase = num_to_modify - num_decrease
        if num_decrease != num_increase:
            attempts += 1
            continue  # Ensure equal number of increases and decreases to preserve sum
        
        decrease_indices = selected[:num_decrease]
        increase_indices = selected[num_decrease:]
        
        # Choose delta
        delta = random.randint(min_step, min_step + max(1, min_step // 5))
        
        # Check if we can decrease without going negative
        can_decrease = all(var[j] >= delta for j in decrease_indices)
        if not can_decrease:
            attempts += 1
            continue
        
        # Apply changes: decrease some, increase others
        for j in decrease_indices:
            var[j] -= delta
        for j in increase_indices:
            var[j] += delta
            
        # Verify sum, uniqueness, and min_step difference from other variations
        if (sum(var) == original_sum and
            tuple(var) not in seen and
            is_valid_variation(var, variations, min_step)):
            seen.add(tuple(var))
            variations.append(var[:])
            
        attempts += 1
    
    return variations

# top_config_nprocs = [1633]
# top_config_nprocs = [1633, 938]
# top_config_nprocs = [1633, 938, 789]
# top_config_nprocs = [1633, 938, 789, 885]
top_config_nprocs = [1674, 960, 726]
min_step = 28
# result = generate_variations_1(top_config_nprocs, min_step, 5)
result = generate_variations_2(top_config_nprocs, min_step, 5)
# result = generate_variations_3(top_config_nprocs, min_step, 5)
print(f"Optimal:\n{top_config_nprocs}")
print(f"Variations:")
for config in result:
    print(config, sum(config))
